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


# ================================================================== everyone
def policy_titles(s: Settings) -> dict[str, str]:
    import yaml
    return {d["id"]: d["title"] for d in (yaml.safe_load(f.read_text()) for f in sorted(s.policies_dir.rglob("*.yaml")))}


def public_facts(s: Settings) -> dict:
    """What the sign-in page may show before anyone signs in: nothing about customers, alerts or models."""
    from ..config import read_yaml
    from .access import load_users
    profile = read_yaml(s.profile_path) if s.profile_path.exists() else {}
    return {"policies": len(policy_titles(s)), "profile_version": profile.get("version"),
            "users_set_up": bool(load_users(s.users_file)), "demo": bool(s.extra.get("demo")),
            # demo sign-ins from config/dashboard.yaml, shown on purpose so anyone can try each role
            "demo_accounts": [{"name": a["name"], "role": a["role"], "title": s.roles[a["role"]]["title"],
                               "password": a["password"]}
                              for a in s.extra.get("demo_accounts", []) if a.get("role") in s.roles]}


def meta(s: Settings, user: User) -> dict:
    """Who is signed in, what they may do, and the names the screens show."""
    if user is None or user.role not in s.roles:
        raise AccessDenied("nobody signed in may not view the dashboard")
    role = s.roles[user.role]
    return {"user": {"name": user.name, "role": user.role, "title": role["title"]},
            "can": list(role.get("can", [])), "sees_personal_data": bool(role.get("sees_personal_data")),
            "roles": {k: v["title"] for k, v in s.roles.items()}, "policy_titles": policy_titles(s),
            "session_minutes": s.extra.get("session_minutes", 30), "demo": bool(s.extra.get("demo"))}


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
          include_decided: bool = False, connector=None) -> list[dict]:
    """Ranked items with their latest decision. With a connector, roles that may view customers also get
    `customer_name` (masked for roles that don't see personal data); otherwise it is None."""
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
    names = connector is not None and can(s, user, "customer.view")
    if names:
        from .access import mask_name, sees_personal_data
        full = sees_personal_data(s, user)
    for r in rows:
        c = connector.customer(r["customer_id"]) if names else None
        name = (c or {}).get("full_name") or None
        r["customer_name"] = (name if full else mask_name(name)) if name else None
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
    from .access import Redactor, mask_record, sees_personal_data
    if not sees_personal_data(s, user):
        # Analysts' notes are free text and may name the customer: mask names there as in the audit trail.
        red = Redactor(connector)
        detail["history"] = [{**h, "note": red(h["note"]) if h.get("note") else h.get("note")} for h in history]
        detail["customer"] = mask_record(detail["customer"]) if detail["customer"] else None
        detail["accounts"] = [mask_record(a) for a in detail["accounts"]]
        detail["transactions"] = [mask_record(t) for t in detail["transactions"]]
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


# ================================================================== auditor
def _pct(n: int, d: int):
    return round(100 * n / d, 1) if d else None


def runs_list(engine, s: Settings, user: User) -> list[dict]:
    require(s, user, "compliance.view")
    with engine.connect() as cx:
        return [dict(r) for r in cx.execute(select(db.runs).order_by(db.runs.c.generated_at.desc())).mappings()]


def _check_rows(engine, run_id: str) -> list[dict]:
    with engine.connect() as cx:
        return [dict(r) for r in cx.execute(select(db.checks).where(db.checks.c.run_id == run_id)).mappings()]


def compliance_by_policy(engine, s: Settings, user: User, run_id: str) -> list[dict]:
    """Control policies: share of applicable records that passed (insufficient evidence counts as not passed).
    Detection policies have no pass rate; their red flags are counted instead."""
    require(s, user, "compliance.view")
    by: dict[str, dict] = {}
    for c in _check_rows(engine, run_id):
        p = by.setdefault(c["policy_id"], {"policy": c["policy_id"], "kind": c["kind"], "fatf": c["fatf"] or [],
                                           "applicable": 0, "passed": 0, "failed": 0, "insufficient": 0})
        for k in ("applicable", "passed", "failed", "insufficient"):
            p[k] += c[k]
    out = []
    for p in sorted(by.values(), key=lambda p: p["policy"]):
        p["score"] = _pct(p["passed"], p["applicable"]) if p["kind"] == "control" else None
        out.append(p)
    return out


def compliance_by_fatf(engine, s: Settings, user: User, run_id: str) -> list[dict]:
    require(s, user, "compliance.view")
    by: dict[str, dict] = {}
    for c in _check_rows(engine, run_id):
        if c["kind"] != "control":
            continue
        for r in c["fatf"] or []:
            x = by.setdefault(r, {"recommendation": r, "applicable": 0, "passed": 0, "policies": set()})
            x["applicable"] += c["applicable"]
            x["passed"] += c["passed"]
            x["policies"].add(c["policy_id"])
    out = []
    for r in sorted(by.values(), key=lambda x: int(x["recommendation"].split(".")[1])):
        out.append({**r, "policies": ", ".join(sorted(r["policies"])), "score": _pct(r["passed"], r["applicable"])})
    return out


def trend(engine, s: Settings, user: User) -> list[dict]:
    require(s, user, "compliance.view")
    out = []
    with engine.connect() as cx:
        for r in cx.execute(select(db.runs).order_by(db.runs.c.generated_at)).mappings():
            t = r["totals"] or {}
            out.append({"run_id": r["run_id"], "generated_at": r["generated_at"], "as_of": r["as_of"],
                        "control_pass_rate": round(100 * t.get("control_pass_rate", 0), 2),
                        "breaches": t.get("breaches"), "red_flags": t.get("red_flags"),
                        "test_run": r["includes_drafts"], "profile_version": r["profile_version"],
                        "data_current": r["data_current"]})
    return out


def audit_trail(s: Settings, user: User, *, event: str | None = None, limit: int = 500, connector=None) -> dict:
    """The audit log, newest first, with the chain check. Names in it are masked for roles that don't see them."""
    require(s, user, "audit.view")
    import json as _json
    ok, n, why = AuditLog(s.audit_path).verify()
    rows = []
    if s.audit_path.exists():
        for line in s.audit_path.read_text().splitlines():
            if line.strip():
                e = _json.loads(line)
                if event in (None, "", e["event"]):
                    rows.append(e)
    from .access import Redactor, sees_personal_data
    if not sees_personal_data(s, user):
        red = Redactor(connector)
        rows = [{**r, "details": red(_json.dumps(r["details"], ensure_ascii=False, sort_keys=True))} for r in rows]
    return {"intact": ok, "entries": n, "explanation": why, "rows": rows[-limit:][::-1],
            "events": sorted({r["event"] for r in rows}) if event in (None, "") else None}


def export_evidence(engine, s: Settings, user: User, run_id: str) -> "Path":
    """A zip of the run's outputs, the audit entries about it, every file's hash and the chain check."""
    require(s, user, "evidence.export")
    import hashlib
    import json as _json
    import zipfile
    from pathlib import Path
    with engine.connect() as cx:
        run = cx.execute(select(db.runs).where(db.runs.c.run_id == run_id)).mappings().first()
    if run is None:
        raise ActionError(f"no run {run_id}")
    run_dir = Path(run["path"])
    if not run_dir.exists():
        raise ActionError(f"the run folder {run_dir} is no longer there")
    ok, n, why = AuditLog(s.audit_path).verify()
    entries = []
    if s.audit_path.exists():
        for line in s.audit_path.read_text().splitlines():
            if line.strip() and run_id in line:
                entries.append(_json.loads(line))
    s.export_dir.mkdir(parents=True, exist_ok=True)
    out = s.export_dir / f"evidence-{run_id}-{_now().replace(':', '').replace('-', '')[:15]}.zip"
    hashes = {}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(run_dir.iterdir()):
            if f.is_file():
                z.write(f, f"run/{f.name}")
                hashes[f"run/{f.name}"] = hashlib.sha256(f.read_bytes()).hexdigest()
        body = "\n".join(_json.dumps(e, sort_keys=True) for e in entries) + "\n"
        z.writestr("audit_entries.jsonl", body)
        hashes["audit_entries.jsonl"] = hashlib.sha256(body.encode()).hexdigest()
        manifest = {"run_id": run_id, "exported_at": _now(), "exported_by": user.name,
                    "audit_chain": {"intact": ok, "entries": n, "explanation": why},
                    "audit_entries_about_this_run": len(entries), "sha256": hashes,
                    "note": "Each audit entry carries its own hash and the previous entry's; check them against "
                            "the full log with `amlengine audit-verify`."}
        z.writestr("MANIFEST.json", _json.dumps(manifest, indent=2))
    log_action(engine, s, user, "evidence_exported", run_id, "", "", {"file": out.name, "files": len(hashes)})
    return out


# ================================================================== data scientist
def _ml_env(s: Settings):
    import dataclasses
    from ..ml import governance
    env = governance.load_env(data_dir=s.data_dir, policies_dir=s.policies_dir, profile_path=s.profile_path,
                              schema_path=s.schema_path, phase3_path=s.phase3_path, audit=s.audit_path)
    over = {k: s.extra[k] for k in ("models_dir", "cards_dir") if s.extra.get(k)}
    return dataclasses.replace(env, **over) if over else env


def _ml_dirs(s: Settings):
    from ..config import Phase3Config
    cfg = Phase3Config.load(s.phase3_path)
    return (s.extra.get("models_dir") or s.root / cfg.get("models_dir"),
            s.extra.get("cards_dir") or s.root / cfg.get("governance.cards_dir"))


def model_status(s: Settings, user: User) -> list[dict]:
    """Every model version: approval state, why it may not be used, and its validation result."""
    require(s, user, "models.view")
    import json as _json
    from ..ml.governance import KINDS, approval_problems
    from ..ml.store import list_models
    models_dir, cards_dir = _ml_dirs(s)
    out = []
    for kind in KINDS:
        for m in list_models(models_dir, kind) if models_dir.exists() else []:
            why = approval_problems(m, cards_dir)
            vpath = cards_dir / "validation" / f"{m['name']}.json"
            v = _json.loads(vpath.read_text()) if vpath.exists() else None
            out.append({"kind": kind, "name": m["name"], "sha256": m["sha256"], "approved": not why,
                        "problems": why, "validation": (v or {}).get("verdict", "not run"),
                        "checks": (v or {}).get("checks", []), "measures": (v or {}).get("measures", {})})
    return out


def feedback_volume(s: Settings, user: User) -> dict:
    require(s, user, "models.view")
    import csv as _csv
    from collections import Counter
    from ..ml.governance import feedback_path
    p = feedback_path(s.data_dir)
    rows = list(_csv.DictReader(p.open(newline=""))) if p.exists() else []
    return {"total": len(rows), "by_decision": dict(Counter(r["decision"] for r in rows)),
            "by_analyst": dict(Counter(r["analyst"] for r in rows)),
            "by_day": dict(sorted(Counter(r["recorded_at"][:10] for r in rows).items())),
            "latest": rows[-1]["recorded_at"] if rows else None}


def drift_check(engine, s: Settings, user: User) -> dict:
    require(s, user, "models.view")
    from ..ml import governance
    r = governance.drift(_ml_env(s))
    log_action(engine, s, user, "drift_checked", "", "", r["status"], {"status": r["status"]})
    return {**r, "text": governance.render_drift(r)}


def retrain(engine, s: Settings, user: User, kind: str) -> dict:
    """Build a new candidate version and validate it. Approved versions stay in use until a card is signed."""
    require(s, user, "models.retrain")
    from ..ml import governance
    if kind not in governance.KINDS:
        raise ActionError(f"unknown model kind {kind}")
    env = _ml_env(s)
    meta = governance.build(kind, env)
    report = governance.validate(kind, env, meta)
    log_action(engine, s, user, "model_retrained", meta["name"], "", "",
               {"sha256": meta["sha256"], "validation": report.get("verdict")})
    return {"name": meta["name"], "validation": report.get("verdict"), "text": governance.render_validation(report),
            "card": str(governance.card_path(env, meta["name"]))}
