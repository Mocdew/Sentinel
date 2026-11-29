"""Gate 4: a planted change on a test source produces the correct proposal, end to end.

Runs in a temporary folder on a copy of the profile, with the invented test
sources in tests/fixtures/watcher (v1 baseline, v2 with planted changes, broken
with a changed page layout). The real profile, policies, lists and audit log are
never touched; only the gate result is added to the real audit log.

  1. baseline: v1, approve what it proposes
  2. planted changes: v2 must give exactly the expected proposals, nothing else
  3. decisions: approve all but one, reject that one with a reason
  4. effects: the profile, list and draft hold exactly the approved changes, the
     rejected one is absent, and a customer in the newly listed country now fails HRC-01
  5. unchanged sources: a repeat check proposes nothing
  6. broken page: an alert, no proposals, no change
  7. throughout: no watcher check changed the profile or a list; the audit chain is intact
"""
from __future__ import annotations

import csv
import json
import shutil
import tempfile
from datetime import date
from pathlib import Path

from ..audit import AuditLog
from ..config import ROOT, DataModel, Profile
from ..data import Dataset, file_sha256
from ..engine import assess
from ..features import compute_features
from ..policies import validate_policies
from .apply import decide
from .fetch import OfflineFetcher
from .lists import ListStore
from .proposals import ProposalStore
from .run import run_watch
from .sources import WatcherConfig

FIXTURES = ROOT / "tests" / "fixtures" / "watcher"
OFFICER = "Gate 4 test officer"

# (target type, name, op, item) -> what the proposal must say
EXPECTED_BASELINE = {
    ("profile_setting", "increased_monitoring_jurisdictions", "add", "BG"),
    ("profile_setting", "increased_monitoring_jurisdictions", "add", "CM"),
    ("profile_setting", "increased_monitoring_jurisdictions", "add", "HT"),
    ("reference_list", "UN-CONSOLIDATED", "load", None),
}
EXPECTED_PLANTED = {
    ("profile_setting", "high_risk_jurisdictions", "add", "YE"): "a country added to the call-for-action list",
    ("profile_setting", "increased_monitoring_jurisdictions", "remove", "CM"): "a country removed from monitoring",
    ("profile_setting", "increased_monitoring_jurisdictions", "add", "VN"): "a country added to monitoring",
    ("reference_list", "UN-CONSOLIDATED", "add_entry", "TSi.004"): "a UN entry added",
    ("reference_list", "UN-CONSOLIDATED", "remove_entry", "TSi.002"): "a UN entry removed",
    ("reference_list", "UN-CONSOLIDATED", "amend_entry", "TSi.003"): "a UN entry amended (new alias)",
    ("profile_setting", "record_retention_years", "set", None): "a new retention period in a publication (5 -> 10 years)",
    ("new_policy", None, "draft", "pub-004"): "a publication matching no policy (draft new policy)",
}
REJECT = ("profile_setting", "increased_monitoring_jurisdictions", "add", "VN")


def _key(p) -> tuple:
    t = p.data["target"]
    return (t["type"], t["name"], t["op"], t["item"])


def _write_customers(folder: Path, model: DataModel, customers: list[dict], as_of: date) -> Path:
    """A dataset with only the customers HRC-01 needs; every other table is empty."""
    defaults = {"customer_type": "individual", "relationship_type": "account_holder", "onboarded_date": "2024-01-01",
                "status": "active", "id_verified_date": "2024-01-01", "risk_rating": "high",
                "risk_rated_date": "2024-01-01", "is_pep": "false", "last_kyc_review_date": "2026-06-01",
                "last_sanctions_screen_date": as_of.isoformat()}
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "labels").mkdir(exist_ok=True)
    for name, ent in model.entities.items():
        cols = [f for f, s in ent.fields.items() if not s.derived]
        with (folder / f"{name}.csv").open("w", newline="") as fh:
            w = csv.DictWriter(fh, cols)
            w.writeheader()
            for row in customers if name == "customers" else []:
                w.writerow({c: row.get(c, defaults.get(c, "")) for c in cols})
    (folder / "manifest.json").write_text(json.dumps({"as_of": as_of.isoformat()}))
    return folder


def _hrc_failures(data_dir: Path, profile_path: Path, policies_dir: Path, schema_path: Path) -> set[str]:
    model = DataModel.load(schema_path)
    profile = Profile.load(profile_path)
    policies, _ = validate_policies(policies_dir, model, profile)
    hrc = [p for p in policies if p.id == "HRC-01"]
    ds = Dataset.load(data_dir, model)
    as_of = date.fromisoformat(ds.manifest["as_of"])
    compute_features(ds, profile, as_of)
    _, findings = assess(hrc, ds, profile, as_of)
    return {f.record_id for f in findings if f.check_id == "high-risk-country-customers" and f.outcome == "fail"}


def run_gate(*, profile_path: Path, policies_dir: Path, schema_path: Path, watcher_path: Path,
             fixtures: Path = FIXTURES, work: Path | None = None) -> dict:
    tmp = Path(work) if work else Path(tempfile.mkdtemp(prefix="gate4-"))
    tmp.mkdir(parents=True, exist_ok=True)
    profile = tmp / "profile.yaml"
    shutil.copy(profile_path, profile)
    cfg = WatcherConfig.load(watcher_path, state_dir=tmp / "watch", drafts_dir=tmp / "drafts")
    audit = tmp / "audit.jsonl"
    store, lists = ProposalStore(cfg.state_dir), ListStore(cfg.state_dir)
    checks: list[dict] = []

    def check(name: str, ok: bool, detail: str = "") -> None:
        checks.append({"check": name, "passed": bool(ok), "detail": detail})

    def watch(stage: str) -> dict:
        before = (file_sha256(profile), _list_sha())
        run = run_watch(cfg, OfflineFetcher(fixtures / stage), profile_path=profile, policies_dir=policies_dir,
                        audit_path=audit, mode=f"gate {stage}", actor="watcher")
        untouched.append((stage, before == (file_sha256(profile), _list_sha())))
        return run

    def _list_sha():
        p = lists.path("UN-CONSOLIDATED")
        return file_sha256(p) if p.exists() else None

    def approve(p, ok=True, note="checked against the source text"):
        return decide(cfg, p, approve=ok, by=OFFICER, note=note, profile_path=profile, policies_dir=policies_dir,
                      schema_path=schema_path, audit_path=audit)

    def new_props(run):
        ids = [p["id"] for s in run["sources"] for p in s["proposals"]]
        return [store.get(i) for i in ids]

    untouched: list[tuple[str, bool]] = []

    # 1. baseline
    run1 = watch("v1")
    got = {_key(p) for p in new_props(run1)}
    check("Baseline copy proposes exactly the expected changes", got == EXPECTED_BASELINE,
          f"{len(got)} proposals" + (f"; unexpected {sorted(map(str, got - EXPECTED_BASELINE))}, "
                                     f"missing {sorted(map(str, EXPECTED_BASELINE - got))}" if got != EXPECTED_BASELINE else ""))
    for p in new_props(run1):
        approve(p)

    # HRC-01 before the planted change: a customer in YE without enhanced due diligence is out of scope
    data = _write_customers(tmp / "data", DataModel.load(schema_path),
                            [{"customer_id": "G4C1", "full_name": "Test Customer One", "country": "YE"},
                             {"customer_id": "G4C2", "full_name": "Test Customer Two", "country": "DE"}],
                            date(2026, 11, 28))
    hrc_before = _hrc_failures(data, profile, policies_dir, schema_path)

    # 2. planted changes
    run2 = watch("v2")
    props2 = new_props(run2)
    got2 = {_key(p): p for p in props2}
    missing = [EXPECTED_PLANTED[k] for k in EXPECTED_PLANTED if k not in got2]
    extra = [p.data["summary"] for k, p in got2.items() if k not in EXPECTED_PLANTED]
    for k, what in EXPECTED_PLANTED.items():
        check(f"Planted: {what}", k in got2, got2[k].data["summary"] if k in got2 else "no proposal")
    check("No proposal beyond the planted changes", not extra, "; ".join(extra) or f"{len(props2)} proposals")
    rr = got2.get(("profile_setting", "record_retention_years", "set", None))
    check("Retention proposal shows old value, new value and the source sentence",
          bool(rr) and rr.data["old_value"] == 5 and rr.data["new_value"] == 10
          and "at least ten years" in rr.data["change"]["evidence"] and "REC-01" in rr.data["affected_policies"],
          rr.data["change"]["evidence"] if rr else "")
    check("Every proposal names the saved copy it came from",
          all(len(p.data["source"]["snapshot_sha256"]) == 64 for p in props2))
    check("No alert on good copies", not run1["alerts"] and not run2["alerts"])

    # 3. decisions
    for k, p in got2.items():
        if k == REJECT:
            approve(p, ok=False, note="gate test: rejected to show a rejection is kept and has no effect")
        else:
            approve(p)

    # 4. effects
    live = Profile.load(profile)
    hr = live.settings["high_risk_jurisdictions"]["value"]
    im = live.settings["increased_monitoring_jurisdictions"]["value"]
    check("Approved: YE added to high-risk jurisdictions", hr == ["KP", "IR", "MM", "YE"], str(hr))
    check("Approved: CM removed; rejected VN not added", im == ["BG", "HT"], str(im))
    check("Approved: record retention now 10 years", live.settings["record_retention_years"]["value"] == 10)
    check("Each approval is a new profile version", live.version == Profile.load(profile_path).version + 6,
          f"version {live.version}")
    rejected = store.get(got2[REJECT].id) if REJECT in got2 else None
    check("Rejected proposal kept with its reason", bool(rejected) and rejected.status == "rejected"
          and "gate test" in (rejected.data["decision"]["note"] or ""))
    entries = lists.load("UN-CONSOLIDATED") or {}
    check("UN list holds exactly the approved entries",
          sorted(entries) == ["TSe.001", "TSi.001", "TSi.003", "TSi.004"]
          and entries.get("TSi.003", {}).get("aliases") == ["Pavro Keltis"], str(sorted(entries)))
    drafts = sorted(cfg.drafts_dir.glob("*.yaml"))
    model = DataModel.load(schema_path)
    pols, issues = validate_policies(policies_dir, model, live)
    check("Unmatched publication became a draft policy the engine does not run",
          len(drafts) == 1 and not issues and all(p.id != drafts[0].stem for p in pols),
          drafts[0].name if drafts else "no draft")
    hrc_after = _hrc_failures(data, profile, policies_dir, schema_path)
    check("Next run uses the new version: a customer in YE without EDD now fails HRC-01",
          "G4C1" not in hrc_before and hrc_after == {"G4C1"}, f"before {sorted(hrc_before)}, after {sorted(hrc_after)}")

    # 5. unchanged
    run3 = watch("v2")
    check("Repeat check of unchanged sources proposes nothing",
          all(s["status"] == "unchanged" for s in run3["sources"]) and not new_props(run3))

    # 6. broken page
    run4 = watch("broken")
    alerts = [(a["source"], a["status"]) for a in run4["alerts"]]
    check("Changed page layout raises an alert, not a silent miss",
          alerts == [("fatf_call_for_action", "extraction_failed")], str(alerts))
    check("Broken page proposes nothing", not new_props(run4))

    # 7. throughout
    check("No watcher check changed the profile or a list by itself", all(ok for _, ok in untouched),
          ", ".join(f"{s}: {'unchanged' if ok else 'CHANGED'}" for s, ok in untouched))
    events = [json.loads(x) for x in audit.read_text().splitlines()]
    n_props = len(store.all())
    n_dec = sum(p.status in ("approved", "rejected") for p in store.all())
    check("Every check, proposal and decision is in the audit log",
          sum(e["event"] == "watcher_proposal" for e in events) == n_props
          and sum(e["event"] == "watcher_decision" for e in events) == n_dec
          and sum(e["event"] == "watcher_check" for e in events) == 4 * 4
          and sum(e["event"] == "watcher_alert" for e in events) == 1,
          f"{n_props} proposals, {n_dec} decisions")
    intact, n, why = AuditLog(audit).verify()
    check("Audit chain intact", intact, why)

    return {"passed": all(c["passed"] for c in checks), "checks": checks, "work_dir": str(tmp)}


def render_gate4(result: dict) -> str:
    n_ok = sum(c["passed"] for c in result["checks"])
    lines = ["Gate 4: regulatory watcher (planted changes on invented test sources)", ""]
    for c in result["checks"]:
        lines.append(f"  {'PASS' if c['passed'] else 'FAIL'}  {c['check']}" + (f"  ({c['detail']})" if c["detail"] else ""))
    lines += ["", f"{n_ok} of {len(result['checks'])} checks passed.",
              "GATE 4 PASSED" if result["passed"] else "GATE 4 FAILED",
              f"Work folder: {result['work_dir']}",
              "Live sources were not contacted. The FATF page addresses and layouts still need confirming on a "
              "first `watch run --live`."]
    return "\n".join(lines)
