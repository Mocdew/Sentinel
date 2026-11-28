import shutil
from pathlib import Path

import pytest
import yaml

from amlengine.catalogue import build_catalogue
from amlengine.config import DEFAULT_POLICIES, DataModel, Profile
from amlengine.policies import validate_policies

EXPECTED_IDS = {"CDD-01", "CDD-02", "CDD-03", "CDD-04", "PEP-01", "HRC-01", "SAN-01", "WIR-01",
                "TM-01", "TM-02", "STR-01", "REC-01"}


@pytest.fixture(scope="module")
def model():
    return DataModel.load()


@pytest.fixture(scope="module")
def profile():
    return Profile.load()


def test_all_twelve_policies_are_valid(model, profile):
    policies, issues = validate_policies(DEFAULT_POLICIES, model, profile)
    assert issues == []
    assert {p.id for p in policies} == EXPECTED_IDS


def test_every_policy_cites_fatf_and_starts_as_draft(model, profile):
    policies, _ = validate_policies(DEFAULT_POLICIES, model, profile)
    for p in policies:
        assert p.fatf and p.status == "draft" and p.review["reviewed_by"] is None


def test_profile_lookups(profile):
    assert profile.lookup("$profile.cdd_occasional_threshold") == 15000
    assert profile.lookup("$profile.wire_full_info_threshold") == 1000
    assert profile.lookup("$profile.record_retention_years") == 5
    assert profile.lookup("$profile.kyc_refresh_months.high") == 12
    with pytest.raises(KeyError):
        profile.lookup("$profile.cash_reporting_threshold")  # disabled add-on
    with pytest.raises(KeyError):
        profile.lookup("$profile.no_such_setting")


def _broken(tmp_path: Path, mutate) -> Path:
    src = DEFAULT_POLICIES / "customer_due_diligence" / "CDD-02.yaml"
    data = yaml.safe_load(src.read_text())
    mutate(data)
    out = tmp_path / "policies"
    out.mkdir()
    (out / "CDD-02.yaml").write_text(yaml.safe_dump(data, sort_keys=False))
    return out


@pytest.mark.parametrize("mutate, expected", [
    (lambda d: d["checks"][0].update(scope={"field": "status", "op": "eq", "value": "actve"}), "not allowed"),
    (lambda d: d["checks"][0].update(rule={"field": "risk_ratting", "op": "exists"}), "no field 'risk_ratting'"),
    (lambda d: d["checks"][0].update(rule={"field": "risk_rating", "op": "gte", "value": 3}), "needs a number field"),
    (lambda d: d["checks"][0].update(rule={"field": "onboarded_date", "op": "within_days", "value": "$profile.nope"}),
     "unknown profile setting"),
    (lambda d: d["checks"][0].update(rule={"field": "customer.risk_rating", "op": "exists"}), "no relation"),
    (lambda d: d["checks"][0].update(fail_message="Customer {customer_idd}"), "no field 'customer_idd'"),
    (lambda d: d.update(status="active"), "must record who reviewed it"),
    (lambda d: d.update(fatf=["Rec 10"]), "fatf must list"),
    (lambda d: d.update(severity="urgent"), "severity must be"),
])
def test_validator_catches_mistakes(tmp_path, model, profile, mutate, expected):
    _, issues = validate_policies(_broken(tmp_path, mutate), model, profile)
    assert any(expected in str(i) for i in issues), [str(i) for i in issues]


def test_catalogue_resolves_profile_values(model, profile):
    policies, issues = validate_policies(DEFAULT_POLICIES, model, profile)
    text = build_catalogue(policies, profile, model, issues)
    assert "0 of 12 policies reviewed" in text
    assert "15,000" in text and "*(profile: cdd_occasional_threshold)*" in text
    for pid in EXPECTED_IDS:
        assert f"## {pid}" in text
