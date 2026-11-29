"""Step 4.2: every change becomes one proposal, matched to the policies and settings it affects."""
import shutil
from pathlib import Path

from amlengine.config import DEFAULT_POLICIES, DEFAULT_PROFILE, Profile
from amlengine.audit import AuditLog
from amlengine.watcher.fetch import OfflineFetcher
from amlengine.watcher.proposals import ProposalStore, affected_policies
from amlengine.watcher.run import run_watch
from amlengine.watcher.sources import DEFAULT_WATCHER, WatcherConfig

FIX = Path(__file__).parent / "fixtures" / "watcher"


def setup(tmp_path):
    profile = tmp_path / "profile.yaml"
    shutil.copy(DEFAULT_PROFILE, profile)
    cfg = WatcherConfig.load(DEFAULT_WATCHER, state_dir=tmp_path / "watch", drafts_dir=tmp_path / "drafts")
    return cfg, profile, tmp_path / "audit.jsonl"


def watch(cfg, profile, audit, stage):
    return run_watch(cfg, OfflineFetcher(FIX / stage), profile_path=profile, policies_dir=DEFAULT_POLICIES,
                     audit_path=audit, mode=f"offline {stage}", actor="test")


def by_source(run):
    return {s["source"]: s for s in run["sources"]}


def test_first_check_proposes_against_the_live_profile_and_changes_nothing(tmp_path):
    cfg, profile, audit = setup(tmp_path)
    before = profile.read_text()
    run = watch(cfg, profile, audit, "v1")
    s = by_source(run)
    assert s["fatf_call_for_action"]["status"] == "no_difference"      # KP, IR, MM already in the profile
    assert [p["summary"] for p in s["fatf_increased_monitoring"]["proposals"]] == [
        "Bulgaria (BG) is now on: FATF jurisdictions under increased monitoring",
        "Cameroon (CM) is now on: FATF jurisdictions under increased monitoring",
        "Haiti (HT) is now on: FATF jurisdictions under increased monitoring"]
    assert len(s["un_consolidated"]["proposals"]) == 1
    assert s["fatf_publications"]["notes"][0]["result"] == "baseline"
    assert profile.read_text() == before                                  # the watcher never edits the profile
    assert not (cfg.state_dir / "lists").exists()
    assert run["alerts"] == []


def test_proposal_carries_old_new_source_text_hash_and_affected_policies(tmp_path):
    cfg, profile, audit = setup(tmp_path)
    watch(cfg, profile, audit, "v1")
    p = ProposalStore(cfg.state_dir).get("WP-0001").data
    assert p["status"] == "pending"
    assert p["target"] == {"type": "profile_setting", "name": "increased_monitoring_jurisdictions", "op": "add",
                           "item": "BG"}
    assert p["old_value"] == [] and p["new_value"] == ["BG"]
    assert p["change"]["evidence"] == 'Listed on the page as "Bulgaria"'
    assert len(p["source"]["snapshot_sha256"]) == 64
    assert p["affected_policies"] == ["HRC-01"]
    assert p["decision"] == {"by": None, "on": None, "note": None}


def test_affected_policies_found_by_the_setting_they_read():
    assert affected_policies(DEFAULT_POLICIES, "high_risk_jurisdictions", []) == ["HRC-01"]
    assert "REC-01" in affected_policies(DEFAULT_POLICIES, "record_retention_years", [])


def test_unchanged_sources_are_logged_and_nothing_is_proposed_twice(tmp_path):
    cfg, profile, audit = setup(tmp_path)
    watch(cfg, profile, audit, "v1")
    run = watch(cfg, profile, audit, "v1")
    assert {s["status"] for s in run["sources"]} == {"unchanged"}
    assert len(ProposalStore(cfg.state_dir).all()) == 4
    events = [e["event"] for e in map(__import__("json").loads, audit.read_text().splitlines())]
    assert events.count("watcher_check") == 8 and events.count("watcher_proposal") == 4
    assert AuditLog(audit).verify()[0]


def test_pending_proposals_are_kept_superseded_or_withdrawn_as_the_source_moves(tmp_path):
    cfg, profile, audit = setup(tmp_path)
    watch(cfg, profile, audit, "v1")
    run = watch(cfg, profile, audit, "v2")          # nobody has decided anything yet
    im = by_source(run)["fatf_increased_monitoring"]
    assert [p["summary"].split(" is")[0] for p in im["proposals"]] == ["Viet Nam (VN)"]
    assert sorted(x["why"] for x in im["skipped"]) == ["duplicate", "duplicate"]    # BG, HT still pending
    store = ProposalStore(cfg.state_dir)
    status = {p.data["summary"]: p.status for p in store.all()}
    assert status["Cameroon (CM) is now on: FATF jurisdictions under increased monitoring"] == "withdrawn"
    loads = [p for p in store.all() if p.data["target"]["op"] == "load"]
    assert [(p.status, p.data["new_value"]["entries"]) for p in loads] == [("superseded", 4), ("pending", 4)]


def test_publication_with_a_new_number_and_one_with_no_match(tmp_path):
    cfg, profile, audit = setup(tmp_path)
    watch(cfg, profile, audit, "v1")
    run = watch(cfg, profile, audit, "v2")
    pubs = by_source(run)["fatf_publications"]["proposals"]
    store = ProposalStore(cfg.state_dir)
    a, b = (store.get(p["id"]).data for p in pubs)
    assert a["target"] == {"type": "profile_setting", "name": "record_retention_years", "op": "set", "item": None}
    assert (a["old_value"], a["new_value"]) == (5, 10) and "REC-01" in a["affected_policies"]
    assert b["target"]["type"] == "new_policy" and b["new_value"][0]["value"] == 3
    assert "Virtual asset service providers must share" in b["change"]["evidence"]


def test_broken_page_raises_an_alert_and_keeps_the_last_good_baseline(tmp_path):
    cfg, profile, audit = setup(tmp_path)
    watch(cfg, profile, audit, "v1")
    run = watch(cfg, profile, audit, "broken")
    cfa = by_source(run)["fatf_call_for_action"]
    assert cfa["status"] == "extraction_failed" and "call for action" in cfa["error"]
    assert [a["source"] for a in run["alerts"]] == ["fatf_call_for_action"]
    assert "ALERT: could not read" in (cfg.state_dir / "runs" / f"{run['run_id']}.md").read_text()
    from amlengine.watcher.store import SnapshotStore
    assert SnapshotStore(cfg.state_dir).latest("fatf_call_for_action")["parsed"]["items"] == ["IR", "KP", "MM"]
    assert Profile.load(profile).settings["high_risk_jurisdictions"]["value"] == ["KP", "IR", "MM"]
