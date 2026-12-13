"""Step 5.2: the officer's screen for watcher proposals."""
from pathlib import Path

import pytest

from amlengine.config import DEFAULT_POLICIES, Profile
from amlengine.dashboard import db, services as sv
from amlengine.watcher.fetch import OfflineFetcher
from amlengine.watcher.run import run_watch
from tests.dashboard_env import build_world

FIX = Path(__file__).parent / "fixtures" / "watcher"
OFFICER = sv.User("Olu Officer", "officer")


@pytest.fixture(scope="module")
def base(tmp_path_factory):
    return build_world(tmp_path_factory.mktemp("officer"))


@pytest.fixture
def world(base, tmp_path):
    import copy
    import shutil
    s = copy.copy(base)
    s.profile_path = tmp_path / "profile.yaml"
    shutil.copy(base.profile_path, s.profile_path)
    s.watch_state, s.audit_path = tmp_path / "watch", tmp_path / "audit.jsonl"
    s.database_url = f"sqlite:///{tmp_path / 'd.db'}"
    s.extra = {**base.extra, "drafts_dir": tmp_path / "drafts"}
    cfg = sv._watch_cfg(s)
    run_watch(cfg, OfflineFetcher(FIX / "v1"), profile_path=s.profile_path, policies_dir=DEFAULT_POLICIES,
              audit_path=s.audit_path, mode="test", actor="watcher")
    return s, db.connect(s.database_url)


def test_officer_sees_pending_proposals_with_old_new_and_source(world):
    s, _ = world
    rows = sv.proposals(s, OFFICER)
    assert len(rows) == 4 and {p["status"] for p in rows} == {"pending"}
    p = sv.proposal(s, OFFICER, rows[0]["id"])
    assert p["old_value"] == [] and p["new_value"] == ["BG"] and p["change"]["evidence"]


def test_approval_goes_through_the_watcher_and_records_the_signed_in_officer(world):
    s, eng = world
    msg = sv.decide_proposal(eng, s, OFFICER, "WP-0001", True, "checked the FATF statement")
    assert "version 2" in msg
    assert Profile.load(s.profile_path).settings["increased_monitoring_jurisdictions"]["value"] == ["BG"]
    assert sv.proposal(s, OFFICER, "WP-0001")["decision"]["by"] == "Olu Officer"
    with pytest.raises(sv.ActionError, match="not pending"):
        sv.decide_proposal(eng, s, OFFICER, "WP-0001", True, "again")
    with pytest.raises(sv.ActionError, match="reason"):
        sv.decide_proposal(eng, s, OFFICER, "WP-0002", False, "")
    assert db.counts(eng)["actions"] == 1


def test_other_roles_cannot_see_or_decide_proposals(world):
    s, eng = world
    for role in ("analyst", "auditor", "data_scientist"):
        with pytest.raises(sv.AccessDenied):
            sv.proposals(s, sv.User("x", role))
        with pytest.raises(sv.AccessDenied):
            sv.decide_proposal(eng, s, sv.User("x", role), "WP-0001", True, "x")
    assert Profile.load(s.profile_path).version == 1
