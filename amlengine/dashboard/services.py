"""Everything a dashboard screen can do. Screens call only these functions.

Each action checks the user's role here (not only by hiding buttons), writes a row
to the dashboard's action log, and writes the same event to the hash-chained audit log.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import insert, select

from ..audit import AuditLog
from . import db
from .settings import Settings


class AccessDenied(Exception):
    pass


class ActionError(Exception):
    pass


@dataclass(frozen=True)
class User:
    name: str
    role: str


def can(s: Settings, user: User | None, permission: str) -> bool:
    return bool(user) and permission in s.roles.get(user.role, {}).get("can", [])


def require(s: Settings, user: User | None, permission: str) -> None:
    if not can(s, user, permission):
        who = f"{user.name} ({user.role})" if user else "nobody signed in"
        raise AccessDenied(f"{who} may not {permission.replace('.', ' ')}")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def log_action(engine, s: Settings, user: User, action: str, item_id: str = "", customer_id: str = "",
               note: str = "", details: dict | None = None) -> dict:
    row = {"ts": _now(), "actor": user.name, "role": user.role, "action": action, "item_id": item_id,
           "customer_id": customer_id, "note": note, "details": details or {}}
    with engine.begin() as cx:
        cx.execute(insert(db.actions), [row])
    AuditLog(s.audit_path).record("dashboard_action", user.name, {k: v for k, v in row.items() if k != "actor"})
    return row


# ================================================================== analyst
QUEUE_DECISIONS = {"true_positive": "True positive", "false_positive": "False positive", "escalate": "Escalated"}
ITEM_ACTIONS = set(QUEUE_DECISIONS) | {"note"}


def queue_runs(engine) -> list[dict]:
    with engine.connect() as cx:
        rows = cx.execute(select(db.runs).where(db.runs.c.has_queue).order_by(db.runs.c.generated_at.desc()))
        return [dict(r) for r in rows.mappings()]


def item_status(engine) -> dict[str, dict]:
    """Latest decision per queue item (notes don't change the status)."""
    out: dict[str, dict] = {}
    with engine.connect() as cx:
        rows = cx.execute(select(db.actions).where(db.actions.c.action.in_(list(QUEUE_DECISIONS)))
                          .order_by(db.actions.c.id)).mappings()
        for r in rows:
            out[r["item_id"]] = dict(r)
    return out


def queue(engine, s: Settings, user: User, run_id: str, *, only_above_cutoff: bool = True,
          include_decided: bool = False) -> list[dict]:
    require(s, user, "queue.view")
    status = item_status(engine)
    q = select(db.queue).where(db.queue.c.run_id == run_id).order_by(db.queue.c.rank)
    if only_above_cutoff:
        q = q.where(db.queue.c.above_cutoff)
    with engine.connect() as cx:
        rows = [dict(r) for r in cx.execute(q).mappings()]
    for r in rows:
        st = status.get(r["item_id"])
        r["status"] = QUEUE_DECISIONS[st["action"]] if st else "Open"
        r["decided_by"] = st["actor"] if st else None
    if not include_decided:
        rows = [r for r in rows if r["status"] in ("Open", "Escalated")]
    return rows


def scenario_alerts(connector, item: dict) -> list[dict]:
    """The alerts behind a scenario item: same customer, scenario and day."""
    if not item["source"].startswith("scenario:") or connector is None:
        return []
    scen = item["source"].split(":", 1)[1]
    return [a for a in connector.alerts(item["customer_id"])
            if a["scenario"] == scen and str(a["created_date"]) == item["day"]]


def item_detail(engine, s: Settings, user: User, connector, run_id: str, item_id: str) -> dict:
    require(s, user, "queue.view")
    with engine.connect() as cx:
        item = cx.execute(select(db.queue).where(db.queue.c.run_id == run_id, db.queue.c.item_id == item_id)).mappings().first()
        if item is None:
            raise ActionError(f"no item {item_id} in {run_id}")
        item = dict(item)
        cid = item["customer_id"]
        fnd = [dict(r) for r in cx.execute(select(db.findings).where(db.findings.c.run_id == run_id,
                                                                    db.findings.c.customer_id == cid)).mappings()]
        flg = [dict(r) for r in cx.execute(select(db.flags).where(db.flags.c.run_id == run_id,
                                                                db.flags.c.customer_id == cid)).mappings()]
        history = [dict(r) for r in cx.execute(select(db.actions).where(db.actions.c.item_id == item_id)
                                               .order_by(db.actions.c.id)).mappings()]
    detail = {"item": item, "findings": fnd, "flags": flg, "history": history, "customer": None, "accounts": [],
              "transactions": [], "alerts": []}
    if require_customer := can(s, user, "customer.view"):
        if connector is not None:
            detail.update(customer=connector.customer(cid), accounts=connector.accounts(cid),
                          transactions=connector.transactions(cid, limit=50), alerts=scenario_alerts(connector, item))
    detail["customer_visible"] = require_customer
    return detail


def act_on_item(engine, s: Settings, user: User, connector, run_id: str, item_id: str, action: str,
                note: str = "") -> str:
    """Mark true/false positive, escalate, or add a note. Decisions on scenario items also feed retraining."""
    require(s, user, "queue.decide")
    if action not in ITEM_ACTIONS:
        raise ActionError(f"unknown action {action}")
    note = (note or "").strip()
    if action in ("escalate", "note") and not note:
        raise ActionError("an escalation or a note needs some text")
    detail = item_detail(engine, s, user, connector, run_id, item_id)
    item = detail["item"]
    fed = []
    if action in ("true_positive", "false_positive"):
        from ..ml.governance import record_feedback
        for a in scenario_alerts(connector, item):
            record_feedback(s.data_dir, a["alert_id"], action, note, user.name, s.audit_path)
            fed.append(a["alert_id"])
    log_action(engine, s, user, action, item_id, item["customer_id"], note,
               {"run_id": run_id, "source": item["source"], "rank": item["rank"], "feedback_alerts": fed})
    if action == "note":
        return "Note added."
    msg = f"{QUEUE_DECISIONS[action]} recorded for {item['customer_id']} ({item['source']}, {item['day']})."
    if fed:
        msg += f" Fed back for retraining as the decision on {', '.join(fed)}."
    elif action != "escalate":
        msg += " Kept in the dashboard log; the ranking model learns from alert decisions only."
    return msg


# ================================================================== officer
def _watch_cfg(s: Settings):
    from ..watcher.sources import WatcherConfig
    return WatcherConfig.load(s.watcher_path, state_dir=s.watch_state, drafts_dir=s.extra.get("drafts_dir"))


def proposals(s: Settings, user: User, *, include_decided: bool = False) -> list[dict]:
    require(s, user, "proposals.view")
    from ..watcher.proposals import ProposalStore
    rows = [p.data for p in ProposalStore(_watch_cfg(s).state_dir).all()]
    return rows if include_decided else [p for p in rows if p["status"] == "pending"]


def proposal(s: Settings, user: User, pid: str) -> dict:
    require(s, user, "proposals.view")
    from ..watcher.proposals import ProposalStore
    try:
        return ProposalStore(_watch_cfg(s).state_dir).get(pid).data
    except KeyError as e:
        raise ActionError(e.args[0]) from e


def decide_proposal(engine, s: Settings, user: User, pid: str, approve: bool, note: str) -> str:
    """Approve or reject as the signed-in officer, through the watcher's own checks and versioning."""
    require(s, user, "proposals.decide")
    from ..watcher.apply import DecisionError, decide
    from ..watcher.proposals import ProposalStore
    cfg = _watch_cfg(s)
    try:
        prop = ProposalStore(cfg.state_dir).get(pid)
        _, message = decide(cfg, prop, approve=approve, by=user.name, note=note, profile_path=s.profile_path,
                            policies_dir=s.policies_dir, schema_path=s.schema_path, audit_path=s.audit_path)
    except KeyError as e:
        raise ActionError(e.args[0]) from e
    except DecisionError as e:
        raise ActionError(str(e)) from e
    log_action(engine, s, user, "proposal_approved" if approve else "proposal_rejected", pid, "", note,
               {"summary": prop.data["summary"]})
    return message
