"""Step 6.3: watcher proposals through the web API, and demo mode's separate copy."""
import hashlib
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from amlengine.api.app import create_app
from amlengine.api.demo import READY, prepare_demo
from amlengine.config import Profile
from amlengine.dashboard import access, db, services as sv
from tests.dashboard_env import build_world

PW = "correct horse battery"
H = {"X-Sentinel": "1"}
ROLES = (("Ana", "analyst"), ("Olu", "officer"), ("Ada", "auditor"), ("Dee", "data_scientist"))


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("api-proposals")
    real = build_world(tmp / "real")
    eng = db.connect(real.database_url)
    db.load_runs(eng, real.reports_dir)
    for name, role in ROLES:
        access.add_user(real, name, role, PW, "admin")
    before = {"profile": sha(real.profile_path), "policies": {f.name: sha(f) for f in real.policies_dir.rglob("*.yaml")},
              "watch": real.watch_state.exists()}
    demo = prepare_demo(real, tmp / "demo")
    return real, demo, before


def client_for(s, name="Olu"):
    c = TestClient(create_app(s), base_url="http://localhost")
    assert c.post("/api/session", json={"name": name, "password": PW}, headers=H).status_code == 200
    return c


def actions(s):
    with db.connect(s.database_url).connect() as cx:
        return [dict(r) for r in cx.execute(select(db.actions).order_by(db.actions.c.id)).mappings()]


def audit(s):
    return [json.loads(x) for x in s.audit_path.read_text().splitlines()]


def test_demo_mode_seeds_invented_proposals_marked_as_fixtures(world):
    _, demo, _ = world
    c = client_for(demo)
    pending = c.get("/api/proposals").json()
    every = c.get("/api/proposals?decided=true").json()
    assert len(pending) == 7 and len(every) == 9
    assert all(p["fixture"] is True for p in every)
    assert {p["target"]["type"] for p in pending} == {"profile_setting", "reference_list", "new_policy"}
    assert {p["status"] for p in every} == {"pending", "withdrawn", "superseded"}
    for p in every:
        assert "applied" not in p and "snapshot_file" not in p["source"]
    assert c.get("/api/meta").json()["demo"] is True
    assert c.get("/api/public").json()["demo"] is True


def test_without_demo_mode_there_are_no_proposals_until_the_watcher_runs(world):
    real, _, _ = world
    c = client_for(real)
    assert c.get("/api/proposals?decided=true").json() == []
    assert c.get("/api/meta").json()["demo"] is False


@pytest.mark.parametrize("name", ["Ana", "Ada", "Dee"])
def test_other_roles_are_refused_every_proposal_route(world, name):
    _, demo, _ = world
    c = client_for(demo, name)
    for r in (c.get("/api/proposals"), c.get("/api/proposals/WP-0001"),
              c.post("/api/proposals/WP-0001/decision", json={"approve": True, "note": "x"}, headers=H)):
        assert r.status_code == 403 and r.json()["error"].startswith("Not allowed")


def test_no_session_is_401_on_every_proposal_route(world):
    _, demo, _ = world
    c = TestClient(create_app(demo), base_url="http://localhost")
    for r in (c.get("/api/proposals"), c.get("/api/proposals/WP-0001"),
              c.post("/api/proposals/WP-0001/decision", json={"approve": True, "note": "x"}, headers=H)):
        assert r.status_code == 401


def test_approving_changes_the_demo_profile_once_and_is_audited(world):
    _, demo, _ = world
    c = client_for(demo)
    n_actions, n_audit = len(actions(demo)), len(audit(demo))
    r = c.post("/api/proposals/WP-0001/decision", json={"approve": True, "note": "Checked the FATF statement"},
               headers=H)
    assert r.status_code == 200 and "version 2" in r.json()["message"]
    p = r.json()["proposal"]
    assert p["status"] == "approved" and p["decision"]["by"] == "Olu" and "applied" not in p
    prof = Profile.load(demo.profile_path)
    assert prof.version == 2 and "BG" in prof.settings["increased_monitoring_jurisdictions"]["value"]
    new = actions(demo)[n_actions:]
    assert [(a["action"], a["item_id"], a["actor"]) for a in new] == [("proposal_approved", "WP-0001", "Olu")]
    events = [e["event"] for e in audit(demo)[n_audit:]]
    assert events.count("watcher_decision") == 1 and events.count("dashboard_action") == 1
    r = c.post("/api/proposals/WP-0001/decision", json={"approve": True, "note": "again"}, headers=H)
    assert r.status_code == 400 and "not pending" in r.json()["error"]
    assert len(actions(demo)) == n_actions + 1


def test_a_rejection_needs_a_reason_and_changes_nothing(world):
    _, demo, _ = world
    c = client_for(demo)
    profile = sha(demo.profile_path)
    r = c.post("/api/proposals/WP-0003/decision", json={"approve": False, "note": " "}, headers=H)
    assert r.status_code == 400 and "reason" in r.json()["error"]
    assert c.get("/api/proposals/WP-0003").json()["status"] == "pending"
    r = c.post("/api/proposals/WP-0003/decision", json={"approve": False, "note": "Not in the plenary outcome"},
               headers=H)
    assert r.status_code == 200 and r.json()["proposal"]["status"] == "rejected" and "Nothing changed" in r.json()["message"]
    assert sha(demo.profile_path) == profile


def test_approving_a_new_policy_writes_a_draft_only_in_the_demo_folder(world):
    real, demo, _ = world
    c = client_for(demo)
    pid = next(p["id"] for p in c.get("/api/proposals").json() if p["target"]["type"] == "new_policy")
    r = c.post(f"/api/proposals/{pid}/decision", json={"approve": True, "note": "Draft for review"}, headers=H)
    assert r.status_code == 200 and "Draft policy" in r.json()["message"]
    assert list(demo.extra["drafts_dir"].rglob("*.yaml"))
    assert not real.extra["drafts_dir"].exists() and not (real.policies_dir / "drafts").exists()


def test_unknown_proposals_are_404(world):
    _, demo, _ = world
    c = client_for(demo)
    assert c.get("/api/proposals/WP-9999").status_code == 404
    r = c.post("/api/proposals/WP-9999/decision", json={"approve": False, "note": "x"}, headers=H)
    assert r.status_code == 404 and r.json()["error"] == "no proposal WP-9999"


def test_the_api_and_the_service_layer_leave_the_same_rows(world):
    _, demo, _ = world
    sv.decide_proposal(db.connect(demo.database_url), demo, sv.User("Olu", "officer"), "WP-0005", False, "same")
    client_for(demo).post("/api/proposals/WP-0006/decision", json={"approve": False, "note": "same"}, headers=H)
    a, b = actions(demo)[-2:]
    strip = lambda r: {k: v for k, v in r.items() if k not in ("id", "ts", "item_id", "details")}
    assert (a["item_id"], b["item_id"]) == ("WP-0005", "WP-0006") and strip(a) == strip(b)
    assert set(a["details"]) == set(b["details"])


def test_no_decision_reached_the_real_files(world):
    real, _, before = world
    assert {"profile": sha(real.profile_path), "policies": {f.name: sha(f) for f in real.policies_dir.rglob("*.yaml")},
            "watch": real.watch_state.exists()} == before
    assert not [e for e in audit(real) if e["event"] in ("watcher_decision", "watcher_run")]
    assert not [a for a in actions(real) if a["action"].startswith("proposal_")]


def test_the_demo_copy_is_reused_and_a_stray_folder_is_refused(world, tmp_path):
    real, demo, _ = world
    again = prepare_demo(real, demo.watch_state.parent)
    from amlengine.watcher.proposals import ProposalStore
    assert len(ProposalStore(again.watch_state).all()) == 9                      # not seeded twice
    assert ProposalStore(again.watch_state).get("WP-0001").status == "approved"  # decisions kept
    assert (demo.watch_state.parent / READY).exists()
    (tmp_path / "stray").mkdir()
    (tmp_path / "stray" / "file.txt").write_text("x")
    with pytest.raises(ValueError, match="no DEMO_READY marker"):
        prepare_demo(real, tmp_path / "stray")
