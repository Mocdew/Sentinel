"""Step 4.3: an officer approves or rejects; only an approval changes anything, as a new version."""
import json
import shutil
from pathlib import Path

import pytest
import yaml

from amlengine.audit import AuditLog
from amlengine.config import DEFAULT_POLICIES, DEFAULT_PROFILE, DEFAULT_SCHEMA, DataModel, Profile
from amlengine.policies import validate_policies
from amlengine.watcher.apply import DecisionError, decide, edit_profile_text
from amlengine.watcher.fetch import OfflineFetcher
from amlengine.watcher.lists import ListStore
from amlengine.watcher.proposals import ProposalStore
from amlengine.watcher.run import run_watch
from amlengine.watcher.sources import DEFAULT_WATCHER, WatcherConfig

FIX = Path(__file__).parent / "fixtures" / "watcher"


@pytest.fixture
def env(tmp_path):
    profile = tmp_path / "profile.yaml"
    shutil.copy(DEFAULT_PROFILE, profile)
    cfg = WatcherConfig.load(DEFAULT_WATCHER, state_dir=tmp_path / "watch", drafts_dir=tmp_path / "drafts")
    audit = tmp_path / "audit.jsonl"

    def watch(stage):
        return run_watch(cfg, OfflineFetcher(FIX / stage), profile_path=profile, policies_dir=DEFAULT_POLICIES,
                         audit_path=audit, mode=stage, actor="test")

    def act(pid, approve=True, by="A. Officer", note="checked against the source"):
        prop = ProposalStore(cfg.state_dir).get(pid)
        return decide(cfg, prop, approve=approve, by=by, note=note, profile_path=profile,
                      policies_dir=DEFAULT_POLICIES, schema_path=DEFAULT_SCHEMA, audit_path=audit)

    def find(text):
        return next(p.id for p in ProposalStore(cfg.state_dir).all() if text in p.data["summary"] and p.status == "pending")

    return type("Env", (), {"cfg": cfg, "profile": profile, "audit": audit, "watch": staticmethod(watch),
                            "act": staticmethod(act), "find": staticmethod(find)})


def test_approve_needs_a_named_officer_and_a_note(env):
    env.watch("v1")
    pid = env.find("Bulgaria")
    for by, note in ((None, "x"), ("", "x"), ("watcher", "x"), ("A. Officer", ""), ("A. Officer", None)):
        with pytest.raises(DecisionError):
            env.act(pid, by=by, note=note)
    assert ProposalStore(env.cfg.state_dir).get(pid).status == "pending"


def test_approving_a_country_makes_a_new_profile_version_and_keeps_the_old(env):
    env.watch("v1")
    before = env.profile.read_text()
    prop, msg = env.act(env.find("Bulgaria"))
    p = Profile.load(env.profile)
    assert p.settings["increased_monitoring_jurisdictions"]["value"] == ["BG"]
    assert p.version == 2 and "version 2" in msg
    assert p.settings["increased_monitoring_jurisdictions"]["last_verified"] is not None
    text = env.profile.read_text()
    assert "# Country profile: FATF baseline" in text and "Taken from memory" in text   # comments kept
    log = yaml.safe_load(text)["changelog"]
    assert log[-1]["proposal"] == prop.id and log[-1]["old"] == [] and log[-1]["new"] == ["BG"]
    kept = env.cfg.state_dir / "history" / "profiles" / "profile-v1.yaml"
    assert kept.read_text() == before
    _, issues = validate_policies(DEFAULT_POLICIES, DataModel.load(DEFAULT_SCHEMA), p)
    assert issues == []
    assert prop.status == "approved" and prop.data["decision"]["by"] == "A. Officer"


def test_reject_changes_nothing_and_the_same_change_is_not_proposed_again(env):
    env.watch("v1")
    before = env.profile.read_text()
    pid = env.find("Cameroon")
    prop, msg = env.act(pid, approve=False, note="awaiting confirmation from the national regulator")
    assert prop.status == "rejected" and "Nothing changed" in msg
    assert env.profile.read_text() == before
    env.watch("v2")                         # later checks keep the rejected record as it was
    kept = ProposalStore(env.cfg.state_dir).get(pid)
    assert kept.status == "rejected" and kept.data["decision"]["note"].startswith("awaiting")


def test_rejected_change_shown_again_by_the_source_is_skipped_not_reproposed(env):
    env.watch("v1")
    env.act(env.find("Haiti"), approve=False, note="not adopted locally")
    shutil.rmtree(env.cfg.state_dir / "snapshots")       # force a fresh read of the same page
    run = env.watch("v1")
    im = next(s for s in run["sources"] if s["source"] == "fatf_increased_monitoring")
    assert [x["why"] for x in im["skipped"] if "Haiti" in x["summary"]] == ["previously rejected"]


def test_a_stale_proposal_is_refused_not_forced(env):
    env.watch("v1")
    env.watch("v2")
    pid = env.find("record_retention_years")
    text = env.profile.read_text().replace("    value: 5\n    unit: years", "    value: 7\n    unit: years")
    env.profile.write_text(text)                            # someone changed it by hand meanwhile
    with pytest.raises(DecisionError, match="drafted against 5"):
        env.act(pid)
    assert Profile.load(env.profile).settings["record_retention_years"]["value"] == 7


def test_a_profile_that_no_longer_reads_is_left_exactly_as_it_was(env):
    env.watch("v1")
    pid = env.find("Bulgaria")
    env.profile.write_text(env.profile.read_text().replace("    value: [KP, IR, MM]", "    value: [KP, IR, MM"))
    before = env.profile.read_text()
    with pytest.raises(DecisionError):
        env.act(pid)
    assert env.profile.read_text() == before


def test_list_load_then_entry_changes_each_make_a_list_version(env):
    env.watch("v1")
    env.act(env.find("First copy"))
    store = ListStore(env.cfg.state_dir)
    assert sorted(store.load("UN-CONSOLIDATED")) == ["TSe.001", "TSi.001", "TSi.002", "TSi.003"]
    env.watch("v2")
    for text in ("New entry TSi.004", "Entry TSi.002 removed", "Entry TSi.003 amended"):
        env.act(env.find(text))
    live = store.load("UN-CONSOLIDATED")
    assert sorted(live) == ["TSe.001", "TSi.001", "TSi.003", "TSi.004"]
    assert live["TSi.003"]["aliases"] == ["Pavro Keltis"]
    assert store.meta("UN-CONSOLIDATED")["version"] == 4
    assert len(list((env.cfg.state_dir / "lists" / "history").glob("*.csv"))) == 3


def test_unmatched_publication_becomes_a_draft_the_engine_does_not_run(env, tmp_path):
    env.watch("v1")
    env.watch("v2")
    prop, msg = env.act(env.find("Virtual asset transfers"))
    path = Path(prop.data["applied"]["path"])
    draft = yaml.safe_load(path.read_text())
    assert draft["status"] == "draft" and draft["checks"] == [] and "within 3 days" in draft["description"]
    # the real policies folder is untouched and still validates
    policies, issues = validate_policies(DEFAULT_POLICIES, DataModel.load(DEFAULT_SCHEMA), Profile.load())
    assert issues == [] and draft["id"] not in {p.id for p in policies}


def test_decided_proposals_cannot_be_decided_again_and_everything_is_logged(env):
    env.watch("v1")
    pid = env.find("Bulgaria")
    env.act(pid)
    with pytest.raises(DecisionError, match="approved, not pending"):
        env.act(pid)
    events = [json.loads(x) for x in env.audit.read_text().splitlines()]
    dec = [e for e in events if e["event"] == "watcher_decision"]
    assert len(dec) == 1 and dec[0]["actor"] == "A. Officer"
    assert dec[0]["details"]["applied"]["old"] == [] and dec[0]["details"]["applied"]["new"] == ["BG"]
    assert AuditLog(env.audit).verify()[0]


def test_edit_profile_text_replaces_a_block_list_and_keeps_comments():
    text = "version: 1\nsettings:\n  x:\n    # a comment\n    value:\n      - A\n      - B\n    set_by: FATF\n  y:\n    value: 2\n"
    out = edit_profile_text(text, "x", ["A", "B", "C"], version=2,
                            entry={"version": 2, "date": "2026-11-29", "note": "n"})
    data = yaml.safe_load(out)
    assert data["settings"]["x"] == {"value": ["A", "B", "C"], "set_by": "FATF"}
    assert data["settings"]["y"] == {"value": 2} and data["version"] == 2 and "# a comment" in out
