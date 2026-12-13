"""Gate 5: each role can do its job on the dashboard, and only its job.

Runs in a temporary folder: a small generated world, four signed-in users (one per role), driven through the
web API (`amlengine/api`) by the real sign-in path, the way the screens in web/ use it. Until step 6.7 it drove
the Streamlit screens; the checks and their meaning are unchanged.

  1. sign-in: no screen without it; a wrong password gets nothing
  2. each role, signed in, is offered only its own screen and completes its tasks
  3. no role can do another role's actions (checked in the service layer, all 4 x 4)
  4. every dashboard action is in the audit log, and the chain is intact
  5. no score reaches a screen without its reasons (the gate world and the real loaded runs)
  6. the earlier gates still pass: Gate 2 and Gate 3 on the latest real ML run, Gate 4 end to end
"""
from __future__ import annotations

import io
import json
import tempfile
import zipfile
from pathlib import Path

from ..audit import AuditLog
from ..config import DEFAULT_POLICIES, ROOT
from ..data import file_sha256
from . import access, connectors, db, services as sv
from .demo import build_world
from .settings import DEFAULT_DASHBOARD, Settings

def _run_data_dir(run_data: dict, current: Path) -> Path | None:
    """Where a run's dataset is now: the recorded path if it still exists, else the configured
    data folder, but only if every file hash the run recorded matches it (the same data, moved)."""
    recorded = Path(run_data["path"])
    if recorded.exists():
        return recorded
    hashes = run_data.get("file_hashes") or {}
    if hashes and all((current / name).exists() and file_sha256(current / name) == h for name, h in hashes.items()):
        return current
    return None


PW = "gate five test password"
USERS = {"analyst": "Gate Analyst", "officer": "Gate Officer", "auditor": "Gate Auditor",
         "data_scientist": "Gate Scientist"}
SCREENS = {"analyst": "Alert queue", "officer": "Proposed changes", "auditor": "Compliance and audit",
           "data_scientist": "Models"}
# The screen each permission opens, as web/src/components/app-shell.tsx offers them (screensFor).
SCREEN_FOR = {"queue.view": "Alert queue", "proposals.view": "Proposed changes",
              "compliance.view": "Compliance and audit", "models.view": "Models"}
H = {"X-Sentinel": "1"}


def _client(s: Settings):
    from fastapi.testclient import TestClient
    from ..api.app import create_app
    return TestClient(create_app(s), base_url="http://localhost")


def _signed_in(s: Settings, role: str):
    """A browser session for the role's gate user, signed in through the API's sign-in route."""
    c = _client(s)
    r = c.post("/api/session", json={"name": USERS[role], "password": PW}, headers=H)
    return c, r


def run_gate5(*, work: Path | None = None, dashboard_config: Path = DEFAULT_DASHBOARD) -> dict:
    from urllib.parse import quote
    from ..watcher.fetch import OfflineFetcher
    from ..watcher.run import run_watch
    tmp = Path(work) if work else Path(tempfile.mkdtemp(prefix="gate5-"))
    s = build_world(tmp)
    eng = db.connect(s.database_url)
    con = connectors.make("file_export", s.data_dir, s.schema_path)
    db.load_runs(eng, s.reports_dir, con)
    for role, name in USERS.items():
        access.add_user(s, name, role, PW, "gate5")
    run_watch(sv._watch_cfg(s), OfflineFetcher(ROOT / "tests" / "fixtures" / "watcher" / "v1"),
              profile_path=s.profile_path, policies_dir=DEFAULT_POLICIES, audit_path=s.audit_path, mode="gate5",
              actor="watcher")
    checks: list[dict] = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "passed": bool(ok), "detail": detail})

    # 1. sign-in
    anon = _client(s)
    check("No screen without signing in",
          anon.get("/api/public").status_code == 200 and anon.get("/api/meta").status_code == 401
          and anon.get("/api/queue/run-test").status_code == 401)
    r = anon.post("/api/session", json={"name": USERS["analyst"], "password": "not the password at all"}, headers=H)
    check("A wrong password gets nothing", r.status_code == 401 and "not recognised" in r.json().get("error", "")
          and not anon.cookies and anon.get("/api/meta").status_code == 401)

    # 2. each role on its own screen
    for role in USERS:
        c, r = _signed_in(s, role)
        shown = [SCREEN_FOR[p] for p in SCREEN_FOR if p in r.json().get("can", [])] if r.status_code == 200 else []
        check(f"{s.roles[role]['title']} sees only their screen", r.status_code == 200 and shown == [SCREENS[role]],
              ", ".join(shown) or f"sign-in {r.status_code}")
        if role == "analyst":
            before = len(sv.queue(eng, s, sv.User(USERS[role], role), "run-test"))
            first = c.get("/api/queue/run-test").json()[0]["item_id"]
            url = f"/api/queue/run-test/{quote(first, safe='')}/actions"
            r = c.post(url, json={"action": "true_positive", "note": ""}, headers=H)
            fed = (s.data_dir / "feedback" / "analyst_decisions.csv")
            check("Analyst marks an item true positive (fed back for retraining)",
                  r.status_code == 200 and "Fed back for retraining" in r.json()["message"] and fed.exists())
            second = c.get("/api/queue/run-test").json()[0]["item_id"]
            url = f"/api/queue/run-test/{quote(second, safe='')}/actions"
            r = c.post(url, json={"action": "escalate", "note": "needs a second look by the MLRO"}, headers=H)
            after = sv.queue(eng, s, sv.User(USERS[role], role), "run-test")
            check("Analyst escalates an item with a note",
                  r.status_code == 200 and "Escalated recorded" in r.json()["message"]
                  and len(after) == before - 1 and any(x["status"] == "Escalated" for x in after))
        elif role == "officer":
            r1 = c.post("/api/proposals/WP-0001/decision", json={"approve": True,
                        "note": "checked against the FATF statement"}, headers=H)
            from ..config import Profile
            approved = Profile.load(s.profile_path).version == 2
            r2 = c.post("/api/proposals/WP-0002/decision", json={"approve": False,
                        "note": "waiting for the national list"}, headers=H)
            props = {p["id"]: p for p in c.get("/api/proposals?decided=true").json()}
            check("Officer approves a proposal (new profile version) and rejects one with a reason",
                  r1.status_code == r2.status_code == 200 and approved and props["WP-0001"]["status"] == "approved"
                  and props["WP-0002"]["status"] == "rejected"
                  and props["WP-0001"]["decision"]["by"] == USERS[role])
        elif role == "auditor":
            scores = c.get("/api/runs/run-test/policies")
            scored = scores.status_code == 200 and len(scores.json()) == 12
            intact = c.get("/api/audit").json().get("intact") is True
            r = c.post("/api/runs/run-test/evidence", headers=H)
            ok_pack = False
            if r.status_code == 200:
                with zipfile.ZipFile(io.BytesIO(r.content)) as z:
                    man = json.loads(z.read("MANIFEST.json"))
                    ok_pack = man["audit_chain"]["intact"] and "run/results.json" in man["sha256"]
            check("Auditor sees scores for all 12 policies, a verified audit trail, and exports evidence",
                  scored and intact and ok_pack)
        else:
            r = c.post("/api/models/network/retrain", headers=H)
            models = c.get("/api/models").json()
            check("Data scientist retrains a model: a validated candidate, not approved",
                  r.status_code == 200 and [m["name"] for m in models] == ["network-v1"] and not models[0]["approved"]
                  and models[0]["validation"] in ("passed", "failed"), "" if r.status_code == 200 else r.text)
            check("Data scientist sees analyst feedback volume",
                  c.get("/api/models/feedback").json()["total"] >= 1)

    # 3. no role can do another's actions
    item = sv.queue(eng, s, sv.User("x", "analyst"), "run-test", only_above_cutoff=False, include_decided=True)[0]["item_id"]
    attempts = {
        "analyst": lambda u: sv.act_on_item(eng, s, u, con, "run-test", item, "note", "x"),
        "officer": lambda u: sv.decide_proposal(eng, s, u, "WP-0003", True, "x"),
        "auditor": lambda u: sv.export_evidence(eng, s, u, "run-test"),
        "data_scientist": lambda u: sv.retrain(eng, s, u, "network"),
    }
    leaks = []
    for owner, act in attempts.items():
        for role in USERS:
            if role == owner:
                continue
            try:
                act(sv.User("intruder", role))
                leaks.append(f"{role} did {owner}'s action")
            except sv.AccessDenied:
                pass
    check("No role can do another role's actions (12 attempts refused)", not leaks, "; ".join(leaks))

    # 4. audit
    events = [json.loads(x) for x in s.audit_path.read_text().splitlines()]
    n_actions = db.counts(eng)["actions"]
    logged = sum(e["event"] == "dashboard_action" for e in events)
    check("Every dashboard action is in the audit log", logged == n_actions and n_actions >= 6,
          f"{n_actions} actions, {logged} audit entries")
    check("Every sign-in attempt is in the audit log",
          sum(e["event"] == "dashboard_sign_in" for e in events) == 4
          and sum(e["event"] == "dashboard_sign_in_failed" for e in events) == 1)
    intact, n, why = AuditLog(s.audit_path).verify()
    check("Audit chain intact", intact, why)

    # 5. reasons
    def unexplained(engine):
        from sqlalchemy import select
        with engine.connect() as cx:
            bad = sum(1 for r in cx.execute(select(db.queue.c.reasons)).scalars() if not r)
            bad += sum(1 for r in cx.execute(select(db.findings.c.reasons)).scalars() if not r)
            bad += sum(1 for r in cx.execute(select(db.flags.c.reasons)).scalars() if not r)
            total = sum(db.counts(engine)[t] for t in ("queue", "findings", "ml_flags"))
        return bad, total

    bad, total = unexplained(eng)
    check("No score or finding without reasons (gate world)", bad == 0, f"{total} items")
    real = Settings.load(dashboard_config)
    real_eng = db.connect(f"sqlite:///{tmp / 'real.db'}")
    real_con = connectors.make(real.evidence_connector, real.data_dir, real.schema_path)
    db.load_runs(real_eng, real.reports_dir, real_con if real_con.available() else None)
    bad, total = unexplained(real_eng)
    check("No score or finding without reasons (every real run loaded)", bad == 0 and total > 0, f"{total} items")

    # 6. earlier gates
    from ..evaluate import evaluate_run, gate3
    runs = sorted(p for p in real.reports_dir.glob("run-*") if (p / "ml_run.json").exists())
    if runs:
        rd = runs[-1]
        data_path = _run_data_dir(json.loads((rd / "results.json").read_text())["data"], real.data_dir)
        if data_path is None:
            check("Gate 2 still passes on the latest ML run", False,
                  f"{rd.name}: its dataset is no longer at the recorded path, and {real.data_dir} does not match its hashes")
        else:
            ev = evaluate_run(rd, data_path / "labels" / "planted_cases.csv")
            check("Gate 2 still passes on the latest ML run", ev["gate_passed"], f"{rd.name}: {ev['caught']} of {ev['planted']}")
        g3 = gate3(rd, real.phase3_path)
        check("Gate 3 still passes on the latest ML run", bool(g3) and g3["verdict"]["passed"], rd.name)
    else:
        check("Gate 2 and Gate 3 still pass", False, "no ML run in reports/; run `assess --ml` first")
    from ..watcher.gate import run_gate
    g4 = run_gate(profile_path=real.profile_path, policies_dir=real.policies_dir, schema_path=real.schema_path,
                  watcher_path=real.watcher_path, work=tmp / "gate4")
    check("Gate 4 still passes", g4["passed"], f"{sum(c['passed'] for c in g4['checks'])} of {len(g4['checks'])}")
    return {"passed": all(c["passed"] for c in checks), "checks": checks, "work_dir": str(tmp)}


def render_gate5(result: dict) -> str:
    n = sum(c["passed"] for c in result["checks"])
    lines = ["Gate 5: dashboard (four roles on a generated test world, through the real sign-in)", ""]
    for c in result["checks"]:
        lines.append(f"  {'PASS' if c['passed'] else 'FAIL'}  {c['check']}" + (f"  ({c['detail']})" if c["detail"] else ""))
    lines += ["", f"{n} of {len(result['checks'])} checks passed.",
              "GATE 5 PASSED" if result["passed"] else "GATE 5 FAILED", f"Work folder: {result['work_dir']}"]
    return "\n".join(lines)
