"""Gate 5: each role can do its job on the dashboard, and only its job.

Runs in a temporary folder: a small generated world, four signed-in users (one per
role), the screens driven through Streamlit's test runner by the real sign-in path.

  1. sign-in: no screen without it; a wrong password gets nothing
  2. each role, signed in on the screen, sees only its own screen and completes its tasks
  3. no role can do another role's actions (checked in the service layer, all 4 x 4)
  4. every dashboard action is in the audit log, and the chain is intact
  5. no score reaches a screen without its reasons (the gate world and the real loaded runs)
  6. the earlier gates still pass: Gate 2 and Gate 3 on the latest real ML run, Gate 4 end to end
"""
from __future__ import annotations

import copy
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


APP = str(Path(__file__).with_name("app.py"))
PW = "gate five test password"
USERS = {"analyst": "Gate Analyst", "officer": "Gate Officer", "auditor": "Gate Auditor",
         "data_scientist": "Gate Scientist"}
SCREENS = {"analyst": "Alert queue", "officer": "Proposed changes", "auditor": "Compliance and audit",
           "data_scientist": "Models"}


def _signed_in(s: Settings, role: str):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=180)
    real = copy.copy(s)
    real.extra = {**s.extra, "test_mode": False}
    at.session_state["settings"] = real
    at.run()
    at.text_input(key="si_name").input(USERS[role])
    at.text_input(key="si_password").input(PW)
    at.button[0].click().run()
    return at


def _ok(at) -> bool:
    return not at.exception


def run_gate5(*, work: Path | None = None, dashboard_config: Path = DEFAULT_DASHBOARD) -> dict:
    from streamlit.testing.v1 import AppTest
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
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["settings"] = copy.copy(s)
    at.session_state["settings"].extra = {**s.extra, "test_mode": False}
    at.run()
    check("No screen without signing in", _ok(at) and not at.header and at.title[0].value == "Sentinel")
    at.text_input(key="si_name").input(USERS["analyst"])
    at.text_input(key="si_password").input("not the password at all")
    at.button[0].click().run()
    check("A wrong password gets nothing", _ok(at) and not at.header and any("not recognised" in e.value for e in at.error))

    # 2. each role on its own screen
    for role in USERS:
        at = _signed_in(s, role)
        shown = list(at.sidebar.radio[0].options) if at.sidebar.radio else []
        check(f"{s.roles[role]['title']} sees only their screen", _ok(at) and shown == [SCREENS[role]],
              ", ".join(shown) or str(at.exception))
        if role == "analyst":
            before = len(sv.queue(eng, s, sv.User(USERS[role], role), "run-test"))
            at.button(key="qb_true_positive").click().run()
            fed = (s.data_dir / "feedback" / "analyst_decisions.csv")
            check("Analyst marks an item true positive (fed back for retraining)",
                  _ok(at) and any("Fed back for retraining" in m.value for m in at.success) and fed.exists())
            at.text_area(key="q_note").input("needs a second look by the MLRO").run()
            at.button(key="qb_escalate").click().run()
            after = sv.queue(eng, s, sv.User(USERS[role], role), "run-test")
            check("Analyst escalates an item with a note",
                  _ok(at) and any("Escalated recorded" in m.value for m in at.success)
                  and len(after) == before - 1 and any(r["status"] == "Escalated" for r in after))
        elif role == "officer":
            at.text_area(key="p_note").input("checked against the FATF statement").run()
            at.button(key="pb_approve").click().run()
            from ..config import Profile
            approved = Profile.load(s.profile_path).version == 2
            at.text_area(key="p_note").input("waiting for the national list").run()
            at.button(key="pb_reject").click().run()
            props = {p["id"]: p for p in sv.proposals(s, sv.User(USERS[role], role), include_decided=True)}
            check("Officer approves a proposal (new profile version) and rejects one with a reason",
                  _ok(at) and approved and props["WP-0001"]["status"] == "approved"
                  and props["WP-0002"]["status"] == "rejected"
                  and props["WP-0001"]["decision"]["by"] == USERS[role])
        elif role == "auditor":
            scored = bool(at.dataframe) and len(at.dataframe[0].value) == 12
            intact = any("Audit chain intact" in m.value for m in at.success)
            at.button(key="a_export").click().run()
            packs = sorted(s.export_dir.glob("evidence-run-test-*.zip"))
            ok_pack = False
            if packs:
                with zipfile.ZipFile(packs[-1]) as z:
                    man = json.loads(z.read("MANIFEST.json"))
                    ok_pack = man["audit_chain"]["intact"] and "run/results.json" in man["sha256"]
            check("Auditor sees scores for all 12 policies, a verified audit trail, and exports evidence",
                  _ok(at) and scored and intact and ok_pack)
        else:
            at.selectbox(key="m_kind").select("network").run()
            at.button(key="m_retrain").click().run()
            models = sv.model_status(s, sv.User(USERS[role], role))
            check("Data scientist retrains a model: a validated candidate, not approved",
                  _ok(at) and [m["name"] for m in models] == ["network-v1"] and not models[0]["approved"]
                  and models[0]["validation"] in ("passed", "failed"), str(at.exception) if at.exception else "")
            check("Data scientist sees analyst feedback volume",
                  sv.feedback_volume(s, sv.User(USERS[role], role))["total"] >= 1)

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
