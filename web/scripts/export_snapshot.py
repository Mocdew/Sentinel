"""Export a read-only snapshot of the dashboard data for the web prototype.

Calls the same service functions the Streamlit screens use, as one user per role, so the
prototype sees the shapes a future API would return. Writes nothing except the JSON file.

    .venv/bin/python web/scripts/export_snapshot.py [--fixture-proposals GATE4_WORK_DIR]

With no live watcher state yet, --fixture-proposals reads the proposals a Gate 4 run made from
its invented offline sources (run_gate(work=...)), keeps three decided and reopens the rest, so
the officer screen has something to show. They are marked "fixture" in the snapshot.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from amlengine.dashboard import connectors, db, services as sv
from amlengine.dashboard.settings import DEFAULT_DASHBOARD, Settings

OUT = Path(__file__).resolve().parents[1] / "src" / "data" / "snapshot.json"
QUEUE_ITEMS = 25      # queue rows with full detail
AUDIT_ROWS = 60


def policy_titles() -> dict[str, str]:
    import yaml
    from amlengine.cli import DEFAULT_POLICIES
    return {d["id"]: d["title"] for d in (yaml.safe_load(p.read_text()) for p in sorted(DEFAULT_POLICIES.rglob("*.yaml")))}


def fixture_proposals(work: Path) -> list[dict]:
    from amlengine.watcher.proposals import ProposalStore
    out = []
    for i, p in enumerate(p.data for p in ProposalStore(work / "watch").all()):
        p = {k: v for k, v in p.items() if k != "applied"}      # holds local temp paths
        if i < 9 and i not in (1, 4) and p["status"] != "rejected":   # keep a few decided for history
            p["status"], p["decision"] = "pending", None
        out.append({**p, "fixture": True})
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--fixture-proposals", type=Path)
    args = ap.parse_args()
    s = Settings.load(DEFAULT_DASHBOARD)
    eng = db.connect(s.database_url)
    con = connectors.make(s.evidence_connector, Path(s.data_dir), Path(s.schema_path))
    con = con if con.available() else None
    analyst, officer = sv.User("Prototype", "analyst"), sv.User("Prototype", "officer")
    auditor, scientist = sv.User("Prototype", "auditor"), sv.User("Prototype", "data_scientist")

    runs = sv.queue_runs(eng)
    run_id = runs[0]["run_id"] if runs else None
    queue = sv.queue(eng, s, analyst, run_id, only_above_cutoff=True, include_decided=True)[:QUEUE_ITEMS] if run_id else []
    details = {q["item_id"]: sv.item_detail(eng, s, analyst, con, run_id, q["item_id"]) for q in queue}
    for d in details.values():
        d["transactions"] = d["transactions"][:30]

    all_runs = sv.runs_list(eng, s, auditor)
    audit_run = next((r["run_id"] for r in all_runs if r["run_id"] == run_id), all_runs[0]["run_id"] if all_runs else None)
    trail = sv.audit_trail(s, auditor, connector=con)
    trail["rows"] = trail["rows"][:AUDIT_ROWS]

    snap = {
        "queue_runs": runs,
        "queue_run_id": run_id,
        "queue": queue,
        "details": details,
        "proposals": (fixture_proposals(args.fixture_proposals) if args.fixture_proposals
                      else sv.proposals(s, officer, include_decided=True)),
        "runs": all_runs,
        "audit_run_id": audit_run,
        "by_policy": {r["run_id"]: sv.compliance_by_policy(eng, s, auditor, r["run_id"]) for r in all_runs},
        "by_fatf": {r["run_id"]: sv.compliance_by_fatf(eng, s, auditor, r["run_id"]) for r in all_runs},
        "policy_titles": policy_titles(),
        "trend": sv.trend(eng, s, auditor),
        "audit": trail,
        "models": sv.model_status(s, scientist),
        "feedback": sv.feedback_volume(s, scientist),
        "roles": s.roles,
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(snap, indent=1, default=str, ensure_ascii=False))
    print(f"{OUT}: {len(queue)} queue items, {len(snap['proposals'])} proposals, {len(all_runs)} runs, "
          f"{len(snap['models'])} models, {len(trail['rows'])} audit rows")


if __name__ == "__main__":
    main()
