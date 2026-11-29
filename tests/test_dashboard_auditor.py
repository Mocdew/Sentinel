"""Step 5.3: the auditor's read-only view: scores, trend, audit trail and evidence export."""
import json
import zipfile
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from amlengine.dashboard import connectors, db, services as sv
from tests.dashboard_env import build_world

APP = str(Path(sv.__file__).with_name("app.py"))
AUDITOR = sv.User("Ada Auditor", "auditor")


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    s = build_world(tmp_path_factory.mktemp("auditor"))
    eng = db.connect(s.database_url)
    db.load_runs(eng, s.reports_dir, connectors.make("file_export", s.data_dir, s.schema_path))
    return s, eng


def test_policy_scores_match_the_run_and_detection_policies_have_none(world):
    s, eng = world
    rows = {p["policy"]: p for p in sv.compliance_by_policy(eng, s, AUDITOR, "run-test")}
    assert len(rows) == 12
    res = json.loads((s.reports_dir / "run-test" / "results.json").read_text())
    cdd = [x for x in res["summaries"] if x["policy_id"] == "CDD-01"]
    assert rows["CDD-01"]["score"] == round(100 * sum(x["passed"] for x in cdd) / sum(x["applicable"] for x in cdd), 1)
    assert rows["TM-01"]["kind"] == "detection" and rows["TM-01"]["score"] is None


def test_fatf_scores_cover_the_control_recommendations(world):
    s, eng = world
    recs = [r["recommendation"] for r in sv.compliance_by_fatf(eng, s, AUDITOR, "run-test")]
    assert "R.10" in recs and "R.16" in recs and recs == sorted(recs, key=lambda r: int(r[2:]))


def test_trend_and_audit_trail_with_chain_check(world):
    s, eng = world
    tr = sv.trend(eng, s, AUDITOR)
    assert [t["run_id"] for t in tr] == ["run-test"] and tr[0]["test_run"] is True
    trail = sv.audit_trail(s, AUDITOR)
    assert trail["intact"] and "assessment_run" in trail["events"]


def test_evidence_pack_has_outputs_audit_entries_and_hashes(world):
    s, eng = world
    path = sv.export_evidence(eng, s, AUDITOR, "run-test")
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        man = json.loads(z.read("MANIFEST.json"))
        assert {"run/results.json", "run/report.md", "audit_entries.jsonl", "MANIFEST.json"} <= names
        assert man["audit_chain"]["intact"] and man["audit_entries_about_this_run"] >= 1
        import hashlib
        assert man["sha256"]["run/results.json"] == hashlib.sha256(z.read("run/results.json")).hexdigest()


def test_auditor_is_read_only_and_others_cannot_audit(world):
    s, eng = world
    con = connectors.make("file_export", s.data_dir, s.schema_path)
    with pytest.raises(sv.AccessDenied):
        sv.act_on_item(eng, s, AUDITOR, con, "run-test", "x", "true_positive")
    with pytest.raises(sv.AccessDenied):
        sv.decide_proposal(eng, s, AUDITOR, "WP-0001", True, "x")
    for role in ("analyst", "officer", "data_scientist"):
        with pytest.raises(sv.AccessDenied):
            sv.audit_trail(s, sv.User("x", role))
        with pytest.raises(sv.AccessDenied):
            sv.export_evidence(eng, s, sv.User("x", role), "run-test")


def test_the_screen_shows_scores_and_exports(world):
    s, _ = world
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["settings"] = s
    at.session_state["test_user"] = AUDITOR
    at.run()
    assert not at.exception, at.exception
    assert at.header[0].value == "Compliance and audit trail"
    assert len(at.dataframe[0].value) == 12
    assert any("Audit chain intact" in m.value for m in at.success)
    at.button(key="a_export").click().run()
    assert not at.exception, at.exception
    assert any("Evidence pack written" in m.value for m in at.success)
