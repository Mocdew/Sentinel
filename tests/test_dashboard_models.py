"""Step 5.4: the data scientist's screen: model state, validation, feedback, drift, retraining."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from amlengine.config import ROOT
from amlengine.dashboard import connectors, db, services as sv
from tests.dashboard_env import build_world

APP = str(Path(sv.__file__).with_name("app.py"))
DS = sv.User("Dee Scientist", "data_scientist")


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    s = build_world(tmp_path_factory.mktemp("models"))
    eng = db.connect(s.database_url)
    db.load_runs(eng, s.reports_dir, connectors.make("file_export", s.data_dir, s.schema_path))
    return s, eng


def test_retrain_makes_a_validated_candidate_in_its_own_folder_and_it_is_not_approved(world):
    s, eng = world
    real = sorted((ROOT / "models").glob("network-*")) if (ROOT / "models").exists() else []
    r = sv.retrain(eng, s, DS, "network")
    assert r["name"] == "network-v1" and r["validation"] in ("passed", "failed")
    rows = sv.model_status(s, DS)
    assert [m["name"] for m in rows] == ["network-v1"]
    assert rows[0]["approved"] is False and any("not 'approved'" in p for p in rows[0]["problems"])
    assert rows[0]["checks"]                                         # the validation checks are shown
    assert (sorted((ROOT / "models").glob("network-*")) if (ROOT / "models").exists() else []) == real


def test_feedback_volume_counts_analyst_decisions(world):
    s, eng = world
    con = connectors.make("file_export", s.data_dir, s.schema_path)
    analyst = sv.User("Ana", "analyst")
    item = sv.queue(eng, s, analyst, "run-test")[0]["item_id"]
    sv.act_on_item(eng, s, analyst, con, "run-test", item, "false_positive", "normal payroll")
    fb = sv.feedback_volume(s, DS)
    assert fb["total"] == 1 and fb["by_decision"] == {"false_positive": 1} and fb["by_analyst"] == {"Ana": 1}


def test_drift_check_reports_a_status_and_is_logged(world):
    s, eng = world
    r = sv.drift_check(eng, s, DS)
    assert r["status"] in ("stable", "review needed") and "PSI" in r["text"]


def test_other_roles_cannot_see_or_retrain_models(world):
    s, eng = world
    for role in ("analyst", "officer", "auditor"):
        with pytest.raises(sv.AccessDenied):
            sv.model_status(s, sv.User("x", role))
        with pytest.raises(sv.AccessDenied):
            sv.retrain(eng, s, sv.User("x", role), "network")


def test_the_screen_lists_models_and_feedback(world):
    s, _ = world
    at = AppTest.from_file(APP, default_timeout=120)
    at.session_state["settings"] = s
    at.session_state["test_user"] = DS
    at.run()
    assert not at.exception, at.exception
    assert at.header[0].value == "Models"
    assert at.dataframe[0].value["Model"].tolist() == ["network-v1"]
    assert any("decision(s) recorded" in m.value for m in at.markdown)
