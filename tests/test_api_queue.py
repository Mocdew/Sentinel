"""Step 6.2: the alert queue through the web API."""
import copy
import json
from urllib.parse import quote

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from amlengine.api.app import create_app
from amlengine.dashboard import access, connectors, db, services as sv
from tests.dashboard_env import build_world

PW = "correct horse battery"
H = {"X-Sentinel": "1"}
RUN = "run-test"
ROLES = (("Ana", "analyst"), ("Olu", "officer"), ("Ada", "auditor"), ("Dee", "data_scientist"))


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    s = build_world(tmp_path_factory.mktemp("api-queue"))
    eng = db.connect(s.database_url)
    con = connectors.make("file_export", s.data_dir, s.schema_path)
    db.load_runs(eng, s.reports_dir, con)
    for name, role in ROLES:
        access.add_user(s, name, role, PW, "admin")
    return s, eng, con


def client_for(s, name="Ana"):
    c = TestClient(create_app(s), base_url="http://localhost")
    assert c.post("/api/session", json={"name": name, "password": PW}, headers=H).status_code == 200
    return c


def item_url(item_id, suffix=""):
    return f"/api/queue/{RUN}/{quote(item_id, safe='')}{suffix}"


def actions(eng):
    with eng.connect() as cx:
        return [dict(r) for r in cx.execute(select(db.actions).order_by(db.actions.c.id)).mappings()]


def audit(s):
    return [json.loads(x) for x in s.audit_path.read_text().splitlines()]


def test_the_analyst_sees_the_run_and_its_ranked_queue_with_names(world):
    s, _, con = world
    c = client_for(s)
    runs = c.get("/api/queue/runs").json()
    assert [r["run_id"] for r in runs] == [RUN] and "path" not in runs[0]
    rows = c.get(f"/api/queue/{RUN}").json()
    assert [r["rank"] for r in rows] == [1, 2, 3]
    assert all(r["customer_name"] == con.customer(r["customer_id"])["full_name"] for r in rows)
    assert len(c.get(f"/api/queue/{RUN}?all=true&decided=true").json()) == 4


def test_item_detail_through_the_api(world):
    s, _, _ = world
    c = client_for(s)
    first = c.get(f"/api/queue/{RUN}").json()[0]
    d = c.get(item_url(first["item_id"])).json()
    assert d["item"]["item_id"] == first["item_id"] and d["customer_visible"] is True
    assert d["customer"]["customer_id"] == first["customer_id"] and d["transactions"]


@pytest.mark.parametrize("name", ["Olu", "Ada", "Dee"])
def test_other_roles_are_refused_every_queue_route(world, name):
    s, eng, _ = world
    item = sv.queue(eng, s, sv.User("Ana", "analyst"), RUN)[0]["item_id"]
    c = client_for(s, name)
    for r in (c.get("/api/queue/runs"), c.get(f"/api/queue/{RUN}"), c.get(item_url(item)),
              c.post(item_url(item, "/actions"), json={"action": "true_positive"}, headers=H)):
        assert r.status_code == 403 and r.json()["error"].startswith("Not allowed")


def test_no_session_is_401_on_every_queue_route(world):
    s, _, _ = world
    c = TestClient(create_app(s), base_url="http://localhost")
    for r in (c.get("/api/queue/runs"), c.get(f"/api/queue/{RUN}"), c.get(item_url("x")),
              c.post(item_url("x", "/actions"), json={"action": "note", "note": "n"}, headers=H)):
        assert r.status_code == 401


def test_names_are_masked_through_the_api_for_roles_without_personal_data(world):
    s, _, con = world
    s2 = copy.deepcopy(s)
    s2.roles["analyst"]["sees_personal_data"] = False
    c = client_for(s2)
    rows = c.get(f"/api/queue/{RUN}").json()
    for r in rows:
        full = con.customer(r["customer_id"])["full_name"]
        assert r["customer_name"] == access.mask_name(full) != full
    d = c.get(item_url(rows[0]["item_id"])).json()
    assert d["customer"]["full_name"] == access.mask_name(con.customer(rows[0]["customer_id"])["full_name"])


def test_no_names_for_a_role_that_may_not_view_customers(world):
    s, _, _ = world
    s2 = copy.deepcopy(s)
    s2.roles["analyst"]["can"] = ["queue.view", "queue.decide"]
    rows = client_for(s2).get(f"/api/queue/{RUN}").json()
    assert rows and all(r["customer_name"] is None for r in rows)


def test_a_decision_is_saved_once_audited_and_fed_back(world):
    s, eng, _ = world
    c = client_for(s)
    item = c.get(f"/api/queue/{RUN}").json()[0]
    n_actions, n_audit = len(actions(eng)), len(audit(s))
    r = c.post(item_url(item["item_id"], "/actions"), json={"action": "true_positive", "note": "Checked it"}, headers=H)
    assert r.status_code == 200
    assert r.json()["status"] == "True positive" and "Fed back for retraining" in r.json()["message"]
    new = actions(eng)[n_actions:]
    assert len(new) == 1 and new[0]["actor"] == "Ana" and new[0]["action"] == "true_positive"
    assert new[0]["details"]["feedback_alerts"]
    events = [e["event"] for e in audit(s)[n_audit:]]
    assert events.count("dashboard_action") == 1 and len(events) >= 2          # plus the feedback entry
    open_ids = [q["item_id"] for q in c.get(f"/api/queue/{RUN}").json()]
    assert item["item_id"] not in open_ids
    decided = {q["item_id"]: q for q in c.get(f"/api/queue/{RUN}?decided=true").json()}
    assert decided[item["item_id"]]["status"] == "True positive" and decided[item["item_id"]]["decided_by"] == "Ana"
    assert c.get(item_url(item["item_id"])).json()["history"][-1]["note"] == "Checked it"


def test_an_escalation_needs_text_and_nothing_is_saved_without_it(world):
    s, eng, _ = world
    c = client_for(s)
    item = c.get(f"/api/queue/{RUN}").json()[0]
    before = len(actions(eng))
    r = c.post(item_url(item["item_id"], "/actions"), json={"action": "escalate", "note": "  "}, headers=H)
    assert r.status_code == 400 and "needs some text" in r.json()["error"]
    assert len(actions(eng)) == before


def test_unknown_items_and_actions(world):
    s, _, _ = world
    c = client_for(s)
    r = c.get(item_url("C0|nothing|2026-01-01"))
    assert r.status_code == 404 and r.json()["error"].startswith("no item")
    item = c.get(f"/api/queue/{RUN}").json()[0]
    r = c.post(item_url(item["item_id"], "/actions"), json={"action": "delete"}, headers=H)
    assert r.status_code == 400 and "unknown action" in r.json()["error"]


def test_the_api_and_the_service_layer_leave_the_same_rows(world):
    s, eng, con = world
    rows = sv.queue(eng, s, sv.User("Ana", "analyst"), RUN, only_above_cutoff=False, include_decided=True)
    a, b = rows[-1], rows[-2]
    sv.act_on_item(eng, s, sv.User("Ana", "analyst"), con, RUN, a["item_id"], "note", "same note")
    client_for(s).post(item_url(b["item_id"], "/actions"), json={"action": "note", "note": "same note"}, headers=H)
    via_service, via_api = actions(eng)[-2:]
    for row, item in ((via_service, a), (via_api, b)):
        assert row["item_id"] == item["item_id"] and row["customer_id"] == item["customer_id"]
    strip = lambda r: {k: v for k, v in r.items() if k not in ("id", "ts", "item_id", "customer_id", "details")}
    assert strip(via_service) == strip(via_api)
    assert set(via_service["details"]) == set(via_api["details"])
