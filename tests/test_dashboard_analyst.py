"""Step 5.1: the analyst's ranked queue, item detail and decisions."""
import json
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from amlengine.audit import AuditLog
from amlengine.dashboard import connectors, db, services as sv
from amlengine.ml.governance import feedback_path
from tests.dashboard_env import build_world

APP = str(Path(sv.__file__).with_name("app.py"))
ANALYST = sv.User("Ana Analyst", "analyst")


@pytest.fixture
def world(tmp_path):
    s = build_world(tmp_path)
    eng = db.connect(s.database_url)
    con = connectors.make("file_export", s.data_dir, s.schema_path)
    db.load_runs(eng, s.reports_dir, con)
    return s, eng, con


def test_queue_is_ranked_with_reasons_and_cutoff(world):
    s, eng, _ = world
    rows = sv.queue(eng, s, ANALYST, "run-test")
    assert [r["rank"] for r in rows] == [1, 2, 3] and all(r["reasons"] for r in rows)
    assert len(sv.queue(eng, s, ANALYST, "run-test", only_above_cutoff=False)) == 4
    assert {r["status"] for r in rows} == {"Open"}


def test_item_detail_has_reasons_customer_accounts_transactions_and_alerts(world):
    s, eng, con = world
    first = sv.queue(eng, s, ANALYST, "run-test")[0]
    d = sv.item_detail(eng, s, ANALYST, con, "run-test", first["item_id"])
    assert d["customer"]["customer_id"] == first["customer_id"]
    assert all(a["customer_id"] == first["customer_id"] for a in d["accounts"])
    assert [a["scenario"] for a in d["alerts"]] == [first["source"].split(":")[1]]
    assert d["item"]["reasons"][0].startswith("An alert scenario fired")


def test_true_positive_on_a_scenario_item_feeds_retraining_and_is_logged(world):
    s, eng, con = world
    first = sv.queue(eng, s, ANALYST, "run-test")[0]
    msg = sv.act_on_item(eng, s, ANALYST, con, "run-test", first["item_id"], "true_positive", "confirmed")
    assert "Fed back for retraining" in msg
    fb = feedback_path(s.data_dir).read_text()
    assert "true_positive" in fb and "Ana Analyst" in fb
    assert sv.queue(eng, s, ANALYST, "run-test")[0]["item_id"] != first["item_id"]   # decided items leave the list
    events = [json.loads(x)["event"] for x in Path(s.audit_path).read_text().splitlines()]
    assert "dashboard_action" in events and "analyst_feedback" in events
    assert AuditLog(s.audit_path).verify()[0]


def test_ml_item_decision_is_kept_but_not_fed_to_the_alert_model(world):
    s, eng, con = world
    ml = next(r for r in sv.queue(eng, s, ANALYST, "run-test", only_above_cutoff=False) if r["source"] == "ml:network")
    msg = sv.act_on_item(eng, s, ANALYST, con, "run-test", ml["item_id"], "false_positive")
    assert "learns from alert decisions only" in msg and not feedback_path(s.data_dir).exists()


def test_escalation_needs_a_note_and_other_roles_are_refused(world):
    s, eng, con = world
    item = sv.queue(eng, s, ANALYST, "run-test")[0]["item_id"]
    with pytest.raises(sv.ActionError, match="needs some text"):
        sv.act_on_item(eng, s, ANALYST, con, "run-test", item, "escalate", "  ")
    for role in ("officer", "auditor", "data_scientist"):
        with pytest.raises(sv.AccessDenied):
            sv.queue(eng, s, sv.User("x", role), "run-test")
        with pytest.raises(sv.AccessDenied):
            sv.act_on_item(eng, s, sv.User("x", role), con, "run-test", item, "true_positive")
    assert db.counts(eng)["actions"] == 0


def test_the_screen_shows_the_queue_and_records_a_decision(world):
    s, eng, _ = world
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["settings"] = s
    at.session_state["test_user"] = ANALYST
    at.run()
    assert not at.exception, at.exception
    assert at.header[0].value == "Alert queue"
    assert len(at.dataframe[0].value) == 3
    at.text_area(key="q_note").input("escalating for a second look").run()
    at.button(key="qb_escalate").click().run()
    assert not at.exception, at.exception
    assert any("Escalated recorded" in m.value for m in at.success)
    assert db.counts(eng)["actions"] == 1
