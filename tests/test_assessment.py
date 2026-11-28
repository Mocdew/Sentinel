"""End to end: generate data, run every policy, and pass the phase 2 gate."""
import csv
import json
import shutil
from datetime import date

import pytest
import yaml

from amlengine.audit import AuditLog
from amlengine.config import DEFAULT_POLICIES, DEFAULT_PROFILE, DEFAULT_SCHEMA, DataModel, Profile
from amlengine.evaluate import evaluate_run
from amlengine.generator import generate
from amlengine.runner import RunError, run_assessment

AS_OF = date(2026, 11, 28)


def make_data(path, seed, customers=300):
    generate(path, Profile.load(), DataModel.load(), seed=seed, as_of=AS_OF, n_customers=customers)
    return path


def run(tmp, data, policies=DEFAULT_POLICIES, drafts=True, run_id="run-test"):
    return run_assessment(data_dir=data, policies_dir=policies, profile_path=DEFAULT_PROFILE,
                          schema_path=DEFAULT_SCHEMA, out_root=tmp / "reports", audit_path=tmp / "audit.jsonl",
                          include_drafts=drafts, run_id=run_id, actor="tester")


@pytest.fixture(scope="module")
def outcome(tmp_path_factory):
    tmp = tmp_path_factory.mktemp("e2e")
    data = make_data(tmp / "data", seed=11)
    run_meta, paths = run(tmp, data)
    return tmp, data, run_meta, paths


def test_gate_passes(outcome):
    tmp, data, _, paths = outcome
    ev = evaluate_run(paths["results"].parent, data / "labels" / "planted_cases.csv")
    assert ev["missed"] == [] and ev["unexpected"] == [] and ev["unexplained"] == []
    assert ev["gate_passed"] and ev["caught"] == ev["planted"] >= 40


@pytest.mark.parametrize("seed", [101, 202, 303])
def test_gate_passes_on_other_seeds(tmp_path, seed):
    data = make_data(tmp_path / "data", seed=seed)
    _, paths = run(tmp_path, data)
    assert evaluate_run(paths["results"].parent, data / "labels" / "planted_cases.csv")["gate_passed"]


def test_outputs_and_every_finding_explained(outcome):
    _, _, run_meta, paths = outcome
    results = json.loads(paths["results"].read_text())
    assert results["includes_drafts"] is True
    assert results["as_of"] == AS_OF.isoformat()
    assert all(f["message"] and f["reasons"] and f["remediation"] for f in results["findings"])
    assert {f["finding_type"] for f in results["findings"]} == {"breach", "red_flag", "insufficient_evidence"}
    with paths["findings"].open() as fh:
        assert len(list(csv.DictReader(fh))) == len(results["findings"])
    report = paths["report"].read_text()
    assert "Draft policies." in report and "## Results by check" in report


def test_audit_log_records_run_and_detects_tampering(outcome):
    tmp = outcome[0]
    log = AuditLog(tmp / "audit.jsonl")
    ok, n, _ = log.verify()
    assert ok and n >= 1
    entry = json.loads((tmp / "audit.jsonl").read_text().splitlines()[0])
    assert entry["event"] == "assessment_run" and entry["details"]["run_id"] == "run-test"
    assert set(entry["details"]["outputs"]) == {"results.json", "findings.csv", "report.md"}

    copy = tmp / "tampered.jsonl"
    shutil.copy(tmp / "audit.jsonl", copy)
    lines = copy.read_text().splitlines()
    lines[0] = lines[0].replace('"breaches": ', '"breaches": 1')
    copy.write_text("\n".join(lines) + "\n")
    ok, _, why = AuditLog(copy).verify()
    assert not ok and "changed" in why


def test_drafts_are_not_run_unless_asked(outcome, tmp_path):
    _, data, _, _ = outcome
    with pytest.raises(RunError, match="No signed-off"):
        run(tmp_path, data, drafts=False)


def test_only_signed_off_policies_run_by_default(outcome, tmp_path):
    _, data, _, _ = outcome
    pols = tmp_path / "policies"
    shutil.copytree(DEFAULT_POLICIES, pols)
    path = pols / "reporting_and_records" / "REC-01.yaml"
    doc = yaml.safe_load(path.read_text())
    doc.update(status="active", review={"reviewed_by": "Test Reviewer", "reviewed_on": "2026-11-28", "notes": None})
    path.write_text(yaml.safe_dump(doc, sort_keys=False))
    run_meta, paths = run(tmp_path, data, policies=pols, drafts=False, run_id="run-active")
    assert [p["id"] for p in run_meta["policies"]] == ["REC-01"] and run_meta["includes_drafts"] is False
    assert "Draft policies." not in paths["report"].read_text()
