"""Step 6.4: the auditor's compliance scores, trend, audit trail and evidence pack through the web API."""
import io
import json
import zipfile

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
AUDITOR = sv.User("Ada", "auditor")


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    s = build_world(tmp_path_factory.mktemp("api-auditor"))
    eng = db.connect(s.database_url)
    con = connectors.make("file_export", s.data_dir, s.schema_path)
    db.load_runs(eng, s.reports_dir, con)
    for name, role in ROLES:
        access.add_user(s, name, role, PW, "admin")
    return s, eng, con


def client_for(s, name="Ada"):
    c = TestClient(create_app(s), base_url="http://localhost")
    assert c.post("/api/session", json={"name": name, "password": PW}, headers=H).status_code == 200
    return c


GETS = ["/api/runs", f"/api/runs/{RUN}/policies", f"/api/runs/{RUN}/fatf", "/api/trend", "/api/audit"]


def test_the_auditor_sees_runs_scores_and_trend_as_the_service_gives_them(world):
    s, eng, _ = world
    c = client_for(s)
    runs = c.get("/api/runs").json()
    assert [r["run_id"] for r in runs] == [RUN] and "path" not in runs[0] and "policies" not in runs[0]
    assert runs[0]["totals"]["control_pass_rate"] == sv.runs_list(eng, s, AUDITOR)[0]["totals"]["control_pass_rate"]
    assert c.get(f"/api/runs/{RUN}/policies").json() == sv.compliance_by_policy(eng, s, AUDITOR, RUN)
    assert c.get(f"/api/runs/{RUN}/fatf").json() == sv.compliance_by_fatf(eng, s, AUDITOR, RUN)
    assert c.get("/api/trend").json() == sv.trend(eng, s, AUDITOR)


def test_the_audit_trail_with_its_chain_check_and_filter(world):
    s, _, _ = world
    c = client_for(s)
    a = c.get("/api/audit").json()
    assert a["intact"] is True and a["entries"] >= 1 and "assessment_run" in a["events"]
    ts = [r["ts"] for r in a["rows"]]
    assert ts == sorted(ts, reverse=True)                                     # newest first
    only = c.get("/api/audit?event=assessment_run").json()
    assert only["rows"] and {r["event"] for r in only["rows"]} == {"assessment_run"}
    assert len(c.get("/api/audit?limit=2").json()["rows"]) == 2


def test_customer_names_are_masked_in_the_auditors_trail(world):
    s, eng, con = world
    name = con.ds.tables["customers"][0]["full_name"]
    sv.log_action(eng, s, sv.User("Ana", "analyst"), "note", "x", "C1", f"spoke to {name}")
    details = json.dumps(client_for(s).get("/api/audit").json()["rows"])
    assert name not in details and access.mask_name(name) in details


@pytest.mark.parametrize("name", ["Ana", "Olu", "Dee"])
def test_other_roles_are_refused_every_auditor_route(world, name):
    s, _, _ = world
    c = client_for(s, name)
    for r in [c.get(u) for u in GETS] + [c.post(f"/api/runs/{RUN}/evidence", headers=H)]:
        assert r.status_code == 403 and r.json()["error"].startswith("Not allowed")


def test_no_session_is_401_on_every_auditor_route(world):
    s, _, _ = world
    c = TestClient(create_app(s), base_url="http://localhost")
    for r in [c.get(u) for u in GETS] + [c.post(f"/api/runs/{RUN}/evidence", headers=H)]:
        assert r.status_code == 401


def test_the_evidence_pack_downloads_as_a_zip_and_is_logged_once(world):
    s, eng, _ = world
    c = client_for(s)
    with eng.connect() as cx:
        before = cx.execute(select(db.actions)).fetchall()
    r = c.post(f"/api/runs/{RUN}/evidence", headers=H)
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert f"evidence-{RUN}-" in r.headers["content-disposition"]
    z = zipfile.ZipFile(io.BytesIO(r.content))
    manifest = json.loads(z.read("MANIFEST.json"))
    assert manifest["run_id"] == RUN and manifest["exported_by"] == "Ada" and manifest["audit_chain"]["intact"]
    assert "run/results.json" in z.namelist()
    with eng.connect() as cx:
        new = cx.execute(select(db.actions)).mappings().fetchall()[len(before):]
    assert [(a["action"], a["item_id"], a["actor"]) for a in new] == [("evidence_exported", RUN, "Ada")]
    assert c.post(f"/api/runs/{RUN}/evidence").status_code == 403          # a write needs the header


def test_an_unknown_run_is_404_for_the_evidence_pack(world):
    s, _, _ = world
    r = client_for(s).post("/api/runs/run-nothing/evidence", headers=H)
    assert r.status_code == 404 and r.json()["error"] == "no run run-nothing"
