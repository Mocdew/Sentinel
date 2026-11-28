"""The synthetic dataset: valid, reproducible, and its labels exactly match the data.

The field-level checks below re-derive which records break each policy straight
from the CSV files, independently of the generator, and require that set to equal
the planted labels: no unlabelled breach in the background, no label without one.
"""
import csv
import filecmp
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from amlengine.config import DEFAULT_POLICIES, DataModel, Profile
from amlengine.dataset import validate_dataset, validate_labels
from amlengine.generator import generate
from amlengine.policies import load_policies

AS_OF = date(2026, 11, 28)


@pytest.fixture(scope="module")
def env():
    return DataModel.load(), Profile.load()


@pytest.fixture(scope="module")
def data(tmp_path_factory, env):
    model, profile = env
    out = tmp_path_factory.mktemp("synthetic")
    generate(out, profile, model, seed=7, as_of=AS_OF, n_customers=400)
    return out


def rows(data: Path, name: str) -> list[dict]:
    with (data / f"{name}.csv").open(newline="") as fh:
        return list(csv.DictReader(fh))


def labelled(data: Path, policy: str, check: str, outcome: str = "fail") -> set[str]:
    out = set()
    for r in rows(data / "labels", "planted_cases"):
        if r["policy_id"] == policy and r["check_id"] == check and r["expected_outcome"] == outcome:
            out.update(r["record_ids"].split(";"))
    return out


def d(s: str) -> date | None:
    return date.fromisoformat(s[:10]) if s else None


def months_before(day: date, months: int) -> date:
    y, m = divmod(day.month - 1 - months, 12)
    year, month = day.year + y, m + 1
    for dd in (day.day, 30, 29, 28):
        try:
            return date(year, month, dd)
        except ValueError:
            continue


def test_dataset_matches_data_model(data, env):
    counts, problems = validate_dataset(data, env[0])
    assert problems == []
    assert counts["transactions"] > 10_000


def test_labels_point_at_real_policies_and_records(data, env):
    labels, problems = validate_labels(data, env[0], load_policies(DEFAULT_POLICIES))
    assert problems == []
    assert {r["policy_id"] for r in labels if r["policy_id"]} == {p.id for p in load_policies(DEFAULT_POLICIES)}
    assert {r["typology"] for r in labels if r["expected_outcome"] == "detect"} == {
        "mule_ring", "circular_flow", "sanctions_name_variant", "structuring_evasive", "pass_through_evasive"}
    assert {r["typology"] for r in labels if r["ground_truth"] == "legitimate"} == {
        "decoy_payroll", "decoy_family", "decoy_seasonal_cash", "decoy_namesake", "decoy_property_sale",
        "decoy_group_collection"}


def test_same_seed_gives_identical_files(tmp_path, env):
    model, profile = env
    a, b = tmp_path / "a", tmp_path / "b"
    generate(a, profile, model, seed=3, as_of=AS_OF, n_customers=150)
    generate(b, profile, model, seed=3, as_of=AS_OF, n_customers=150)
    names = [p.name for p in a.glob("*.csv")]
    match, mismatch, errors = filecmp.cmpfiles(a, b, names + ["manifest.json"], shallow=False)
    assert not mismatch and not errors
    assert filecmp.cmp(a / "labels" / "planted_cases.csv", b / "labels" / "planted_cases.csv", shallow=False)


def test_no_activity_on_or_after_as_of(data):
    assert max(datetime.fromisoformat(t["timestamp"]) for t in rows(data, "transactions")) < datetime(2026, 11, 28)


# ---------------------------------------------------------------- field-level policies, re-derived
def test_cdd01_exact(data):
    cust = {c["customer_id"]: c for c in rows(data, "customers")}
    found = {a["account_id"] for a in rows(data, "accounts")
             if not cust[a["customer_id"]]["id_verified_date"]
             or d(cust[a["customer_id"]]["id_verified_date"]) > d(a["opened_date"])}
    assert found == labelled(data, "CDD-01", "verified-before-activation") and len(found) == 3


def test_cdd02_exact(data):
    found = {c["customer_id"] for c in rows(data, "customers")
             if c["status"] == "active" and not (c["risk_rating"] and c["risk_rated_date"])}
    assert found == labelled(data, "CDD-02", "risk-rating-assigned") and len(found) == 3


def test_cdd04_exact(data, env):
    cycle = env[1].lookup("$profile.kyc_refresh_months")
    fail, missing = set(), set()
    for c in rows(data, "customers"):
        if c["relationship_type"] != "account_holder" or c["status"] != "active":
            continue
        if not c["risk_rating"]:
            missing.add(c["customer_id"])
        elif d(c["last_kyc_review_date"]) < months_before(AS_OF, cycle[c["risk_rating"]]):
            fail.add(c["customer_id"])
    assert fail == labelled(data, "CDD-04", "kyc-review-current") and len(fail) == 5
    assert missing == labelled(data, "CDD-04", "kyc-review-current", "insufficient_evidence")


def test_pep01_exact(data):
    found = {c["customer_id"] for c in rows(data, "customers")
             if c["is_pep"] == "true" and not (c["senior_approval_date"] and c["edd_completed_date"])}
    assert found == labelled(data, "PEP-01", "pep-approved-and-edd") and len(found) == 2


def test_hrc01_exact(data, env):
    hr = set(env[1].lookup("$profile.high_risk_jurisdictions"))
    customers = rows(data, "customers")
    found = {c["customer_id"] for c in customers if c["country"] in hr and not c["edd_completed_date"]}
    assert found == labelled(data, "HRC-01", "high-risk-country-customers") and len(found) == 1
    cust = {c["customer_id"]: c for c in customers}
    found = set()
    for t in rows(data, "transactions"):
        if t["counterparty_country"] in hr:
            edd = d(cust[t["customer_id"]]["edd_completed_date"])
            if edd is None or edd > d(t["timestamp"]):
                found.add(t["transaction_id"])
    assert found == labelled(data, "HRC-01", "high-risk-country-transactions") and len(found) == 2


def test_san01_exact(data, env):
    days = env[1].lookup("$profile.customer_rescreen_days")
    found = {c["customer_id"] for c in rows(data, "customers")
             if c["status"] == "active" and (AS_OF - d(c["last_sanctions_screen_date"])).days > days}
    assert found == labelled(data, "SAN-01", "customers-rescreened") and len(found) == 4
    found = set()
    for t in rows(data, "transactions"):
        if t["type"] in ("wire_in", "wire_out"):
            ok = t["screening_status"] in ("clear", "false_positive_cleared") or (
                t["screening_status"] == "true_match_blocked" and t["status"] == "blocked")
            if not ok:
                found.add(t["transaction_id"])
    assert found == labelled(data, "SAN-01", "wires-screened") and len(found) == 3


def test_wir01_exact(data, env):
    thr = env[1].lookup("$profile.wire_full_info_threshold")
    need = ["originator_name", "originator_account", "originator_address_or_id", "beneficiary_name", "beneficiary_account"]
    found = {t["transaction_id"] for t in rows(data, "transactions")
             if t["type"] in ("wire_in", "wire_out") and t["cross_border"] == "true" and float(t["amount"]) >= thr
             and not all(t[f] for f in need)}
    assert found == labelled(data, "WIR-01", "full-wire-information") and len(found) == 4


def test_str01_exact(data, env):
    sla = env[1].lookup("$profile.alert_review_sla_days")
    deadline = env[1].lookup("$profile.str_reporting_deadline_days")
    alerts = rows(data, "alerts")
    late = {a["alert_id"] for a in alerts
            if ((d(a["decision_date"]) or AS_OF) - d(a["created_date"])).days > sla}
    assert late == labelled(data, "STR-01", "alerts-decided-on-time") and len(late) == 3
    unescalated = {a["alert_id"] for a in alerts if a["decision"] == "suspicious" and not a["case_id"]}
    assert unescalated == labelled(data, "STR-01", "suspicious-alerts-escalated") and len(unescalated) == 1
    slow = {c["case_id"] for c in rows(data, "cases")
            if ((d(c["report_filed_date"]) or AS_OF) - d(c["escalated_date"])).days > deadline}
    assert slow == labelled(data, "STR-01", "reports-filed-on-time") and len(slow) == 2


def test_rec01_exact(data, env):
    years = env[1].lookup("$profile.record_retention_years")
    found = {s["store_id"] for s in rows(data, "record_stores") if float(s["retention_years"]) < years}
    assert found == labelled(data, "REC-01", "retention-period") and len(found) == 1


def test_sanctions_variant_customer_is_not_an_exact_match(data):
    entries = {e["full_name"] for e in rows(data, "sanctions_entries")}
    aliases = {a for e in rows(data, "sanctions_entries") for a in e["aliases"].split(";") if a}
    label = next(r for r in rows(data / "labels", "planted_cases") if r["typology"] == "sanctions_name_variant")
    name = next(c["full_name"] for c in rows(data, "customers") if c["customer_id"] == label["record_ids"])
    assert name not in entries | aliases
