"""Step 6.5: model status, feedback, drift and retraining through the web API, and on the demo copy."""
import json

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from amlengine.api.app import create_app
from amlengine.api.demo import prepare_demo
from amlengine.dashboard import access, connectors, db, services as sv
from tests.dashboard_env import build_world

PW = "correct horse battery"
H = {"X-Sentinel": "1"}
ROLES = (("Ana", "analyst"), ("Olu", "officer"), ("Ada", "auditor"), ("Dee", "data_scientist"))


def listing(folder):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob("*")) if folder.exists() else []


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("api-models")
    real = build_world(tmp / "real")
    db.load_runs(db.connect(real.database_url), real.reports_dir,
                 connectors.make("file_export", real.data_dir, real.schema_path))
    for name, role in ROLES:
        access.add_user(real, name, role, PW, "admin")
    before = {k: listing(real.extra[k]) for k in ("models_dir", "cards_dir")}
    demo = prepare_demo(real, tmp / "demo")
    return real, demo, before


def client_for(s, name="Dee"):
    c = TestClient(create_app(s), base_url="http://localhost")
    assert c.post("/api/session", json={"name": name, "password": PW}, headers=H).status_code == 200
    return c


def actions(s):
    with db.connect(s.database_url).connect() as cx:
        return [dict(r) for r in cx.execute(select(db.actions).order_by(db.actions.c.id)).mappings()]


def test_retraining_builds_an_unapproved_candidate_and_is_logged_once(world):
    _, demo, _ = world
    c = client_for(demo)
    assert c.get("/api/models").json() == []
    n = len(actions(demo))
    r = c.post("/api/models/network/retrain", headers=H)
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "network-v1" and body["validation"] in ("passed", "failed")
    assert body["card"] == "network-v1.md" and body["text"]                  # a file name, not a server path
    rows = c.get("/api/models").json()
    assert [m["name"] for m in rows] == ["network-v1"] and rows[0]["approved"] is False
    assert rows[0]["problems"] and rows[0]["checks"]
    assert [(a["action"], a["item_id"], a["actor"]) for a in actions(demo)[n:]] == [("model_retrained", "network-v1", "Dee")]
    events = [json.loads(x)["event"] for x in demo.audit_path.read_text().splitlines()]
    assert "dashboard_action" in events


def test_retraining_in_demo_mode_writes_only_to_the_copy(world):
    real, demo, before = world
    assert {k: listing(real.extra[k]) for k in ("models_dir", "cards_dir")} == before
    assert any(p.name.startswith("network-v1") for p in demo.extra["models_dir"].iterdir())
    assert (demo.extra["cards_dir"] / "network-v1.md").exists()


def test_an_unknown_model_kind_is_refused(world):
    _, demo, _ = world
    r = client_for(demo).post("/api/models/crystal-ball/retrain", headers=H)
    assert r.status_code == 400 and "unknown model kind" in r.json()["error"]


def test_drift_check_reports_a_status_and_is_logged(world):
    _, demo, _ = world
    c = client_for(demo)
    n = len(actions(demo))
    r = c.post("/api/models/drift", headers=H)
    assert r.status_code == 200 and r.json()["status"] in ("stable", "review needed") and "PSI" in r.json()["text"]
    assert [a["action"] for a in actions(demo)[n:]] == ["drift_checked"]


def test_feedback_volume_follows_analyst_decisions(world):
    _, demo, _ = world
    eng = db.connect(demo.database_url)
    con = connectors.make("file_export", demo.data_dir, demo.schema_path)
    analyst = sv.User("Ana", "analyst")
    item = sv.queue(eng, demo, analyst, "run-test")[0]["item_id"]
    sv.act_on_item(eng, demo, analyst, con, "run-test", item, "false_positive", "normal payroll")
    fb = client_for(demo).get("/api/models/feedback").json()
    assert fb["total"] == 1 and fb["by_decision"] == {"false_positive": 1} and fb["by_analyst"] == {"Ana": 1}


@pytest.mark.parametrize("name", ["Ana", "Olu", "Ada"])
def test_other_roles_are_refused_every_model_route(world, name):
    _, demo, _ = world
    c = client_for(demo, name)
    for r in (c.get("/api/models"), c.get("/api/models/feedback"), c.post("/api/models/drift", headers=H),
              c.post("/api/models/network/retrain", headers=H)):
        assert r.status_code == 403 and r.json()["error"].startswith("Not allowed")


def test_no_session_is_401_and_writes_need_the_header(world):
    _, demo, _ = world
    anon = TestClient(create_app(demo), base_url="http://localhost")
    for r in (anon.get("/api/models"), anon.get("/api/models/feedback"), anon.post("/api/models/drift", headers=H),
              anon.post("/api/models/network/retrain", headers=H)):
        assert r.status_code == 401
    c = client_for(demo)
    assert c.post("/api/models/drift").status_code == 403
    assert c.post("/api/models/network/retrain").status_code == 403
