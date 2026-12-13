"""Step 5.5: sign-in, roles and hidden personal data."""
import copy
import json
import os
import stat
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from amlengine.dashboard import access, connectors, db, services as sv
from tests.dashboard_env import build_world

APP = str(Path(sv.__file__).with_name("app.py"))
PW = "correct horse battery"


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    s = build_world(tmp_path_factory.mktemp("access"))
    eng = db.connect(s.database_url)
    con = connectors.make("file_export", s.data_dir, s.schema_path)
    db.load_runs(eng, s.reports_dir, con)
    for name, role in (("Ana", "analyst"), ("Olu", "officer"), ("Ada", "auditor"), ("Dee", "data_scientist")):
        access.add_user(s, name, role, PW, "admin")
    return s, eng, con


def test_passwords_are_salted_hashes_and_the_file_is_private(world):
    s, _, _ = world
    text = s.users_file.read_text()
    assert PW not in text and text.count("scrypt$") == 4
    assert stat.S_IMODE(os.stat(s.users_file).st_mode) == 0o600
    a, b = access.hash_password(PW), access.hash_password(PW)
    assert a != b and access.check_password(PW, a) and not access.check_password("wrong password!", a)


def test_sign_in_checks_name_and_password_and_logs_every_attempt(world):
    s, _, _ = world
    assert access.authenticate(s, "Ana", PW) == sv.User("Ana", "analyst")
    assert access.authenticate(s, "Ana", "not the password") is None
    assert access.authenticate(s, "Nobody", PW) is None
    events = [json.loads(x)["event"] for x in s.audit_path.read_text().splitlines()]
    assert events.count("dashboard_sign_in") >= 1 and events.count("dashboard_sign_in_failed") >= 2


def test_repeated_failures_lock_the_name(world):
    s, _, _ = world
    access.add_user(s, "Lou", "analyst", PW, "admin")
    for _ in range(5):
        assert access.authenticate(s, "Lou", "guess guess guess") is None
    assert access.authenticate(s, "Lou", PW) is None                  # right password, but locked
    assert '"dashboard_sign_in_locked"' in s.audit_path.read_text()


def test_weak_passwords_and_unknown_roles_are_refused(world):
    s, _, _ = world
    with pytest.raises(ValueError, match="at least 12"):
        access.add_user(s, "Eve", "analyst", "short", "admin")
    with pytest.raises(ValueError, match="unknown role"):
        access.add_user(s, "Eve", "admin", PW, "admin")


def test_masking_for_roles_without_personal_data(world):
    s, eng, con = world
    assert access.mask_name("Jane Doe") == "J*** D**" and access.mask_account("GB0012345678") == "********5678"
    item = sv.queue(eng, s, sv.User("Ana", "analyst"), "run-test")[0]
    full = sv.item_detail(eng, s, sv.User("Ana", "analyst"), con, "run-test", item["item_id"])
    s2 = copy.deepcopy(s)
    s2.roles["analyst"]["sees_personal_data"] = False
    masked = sv.item_detail(eng, s2, sv.User("Ana", "analyst"), con, "run-test", item["item_id"])
    name = full["customer"]["full_name"]
    assert masked["customer"]["full_name"] == access.mask_name(name) != name
    assert masked["customer"].get("date_of_birth") in (None, "", "(hidden)")


def test_names_in_notes_on_an_item_are_masked_for_roles_without_personal_data(world):
    s, eng, con = world
    item = sv.queue(eng, s, sv.User("Ana", "analyst"), "run-test", include_decided=True)[-1]
    name = con.customer(item["customer_id"])["full_name"]
    sv.act_on_item(eng, s, sv.User("Ana", "analyst"), con, "run-test", item["item_id"], "note", f"called {name}")
    full = sv.item_detail(eng, s, sv.User("Ana", "analyst"), con, "run-test", item["item_id"])
    assert full["history"][-1]["note"] == f"called {name}"
    s2 = copy.deepcopy(s)
    s2.roles["analyst"]["sees_personal_data"] = False
    masked = sv.item_detail(eng, s2, sv.User("Ana", "analyst"), con, "run-test", item["item_id"])
    assert masked["history"][-1]["note"] == f"called {access.mask_name(name)}"
    assert name not in json.dumps(masked, default=str)


def test_auditor_sees_customer_names_masked_in_the_audit_trail(world):
    s, eng, con = world
    name = con.ds.tables["customers"][0]["full_name"]
    sv.log_action(eng, s, sv.User("Ana", "analyst"), "note", "x", "C1", f"spoke to {name}")
    rows = sv.audit_trail(s, sv.User("Ada", "auditor"), event="dashboard_action", connector=con)["rows"]
    assert name not in rows[0]["details"] and access.mask_name(name) in rows[0]["details"]


def test_each_role_sees_only_its_own_screens(world):
    s, _, _ = world
    expect = {"analyst": ["Alert queue"], "officer": ["Proposed changes"],
              "auditor": ["Compliance and audit"], "data_scientist": ["Models"]}
    for role, pages in expect.items():
        allowed = [t for perm, (t, _) in __import__("amlengine.dashboard.app", fromlist=["PAGES"]).PAGES.items()
                   if sv.can(s, sv.User("x", role), perm)]
        assert allowed == pages


def _app(s):
    real = copy.copy(s)
    real.extra = {**s.extra, "test_mode": False}      # the real sign-in path
    at = AppTest.from_file(APP, default_timeout=60)
    at.session_state["settings"] = real
    return at


def test_screen_needs_sign_in_and_a_wrong_password_gets_nothing(world):
    s, _, _ = world
    at = _app(s)
    at.session_state["test_user"] = sv.User("Ana", "analyst")     # ignored outside test mode
    at.run()
    assert not at.exception and at.title[0].value == "Sentinel" and not at.header
    at.text_input(key="si_name").input("Ana")
    at.text_input(key="si_password").input("wrong")
    at.button[0].click().run()
    assert any("not recognised" in e.value for e in at.error) and not at.header


def test_screen_signs_in_and_shows_only_the_role_screen(world):
    s, _, _ = world
    at = _app(s)
    at.run()
    at.text_input(key="si_name").input("Olu")
    at.text_input(key="si_password").input(PW)
    at.button[0].click().run()
    assert not at.exception, at.exception
    assert at.header[0].value == "Proposed changes"
    assert [o for o in at.sidebar.radio[0].options] == ["Proposed changes"]
