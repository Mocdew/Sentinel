"""Rule engine semantics and derived features, on small hand-built records."""
from datetime import date, datetime
from pathlib import Path

import pytest

from amlengine.config import DataModel, Profile
from amlengine.data import Dataset
from amlengine.engine import FAIL, MISSING, PASS, Evaluator, months_before
from amlengine.features import compute_features

AS_OF = date(2026, 11, 28)


@pytest.fixture(scope="module")
def model():
    return DataModel.load()


@pytest.fixture(scope="module")
def profile():
    return Profile.load()


def make_ds(model, **tables) -> Dataset:
    full = {name: [] for name in model.entities}
    full.update(tables)
    return Dataset(model, Path("."), full)


def cust(**kw):
    base = dict(customer_id="C1", full_name="A B", customer_type="individual", relationship_type="account_holder",
                country="XX", onboarded_date=date(2024, 1, 1), status="active", id_verified_date=date(2024, 1, 1),
                risk_rating="low", risk_rated_date=date(2024, 1, 1), is_pep=False, edd_completed_date=None,
                senior_approval_date=None, last_kyc_review_date=date(2025, 1, 1),
                last_sanctions_screen_date=date(2026, 11, 25))
    base.update(kw)
    return base


def leaf(field, op, value=None):
    c = {"field": field, "op": op}
    if value is not None:
        c["value"] = value
    return c


def ev_for(model, profile, **tables):
    return Evaluator(make_ds(model, **tables), profile, AS_OF)


# ---------------------------------------------------------------- leaf tests
def test_comparisons_and_profile_values(model, profile):
    c = cust(risk_rating="high")
    ev = ev_for(model, profile, customers=[c])
    assert ev.evaluate("customers", leaf("risk_rating", "eq", "high"), c).status == PASS
    assert ev.evaluate("customers", leaf("risk_rating", "in", ["low", "medium"]), c).status == FAIL
    r = ev.evaluate("customers", leaf("last_sanctions_screen_date", "within_days", "$profile.customer_rescreen_days"), c)
    assert r.status == PASS
    stale = cust(last_sanctions_screen_date=date(2026, 11, 20))  # 8 days ago, limit 7
    r = ev.evaluate("customers", leaf("last_sanctions_screen_date", "within_days", "$profile.customer_rescreen_days"), stale)
    assert r.status == FAIL and "8 days ago" in r.reasons[0] and "country profile: customer_rescreen_days" in r.reasons[0]


def test_empty_value_is_insufficient_evidence_but_exists_fails(model, profile):
    c = cust(risk_rating=None)
    ev = ev_for(model, profile, customers=[c])
    assert ev.evaluate("customers", leaf("risk_rating", "eq", "high"), c).status == MISSING
    r = ev.evaluate("customers", leaf("risk_rating", "exists"), c)
    assert r.status == FAIL and r.reasons == ["risk rating is not recorded"]


def test_within_months_uses_calendar_months(model, profile):
    assert months_before(date(2026, 3, 31), 1) == date(2026, 2, 28)
    ev = ev_for(model, profile)
    edge = cust(last_kyc_review_date=date(2025, 11, 28))  # exactly 12 months before AS_OF
    assert ev.evaluate("customers", leaf("last_kyc_review_date", "within_months", 12), edge).status == PASS
    over = cust(last_kyc_review_date=date(2025, 11, 27))
    assert ev.evaluate("customers", leaf("last_kyc_review_date", "within_months", 12), over).status == FAIL


def test_relations_and_field_comparisons(model, profile):
    c = cust(id_verified_date=date(2024, 2, 1))
    a = dict(account_id="A1", customer_id="C1", product="current", opened_date=date(2024, 1, 15), status="active",
             closed_date=None)
    ev = ev_for(model, profile, customers=[c], accounts=[a])
    r = ev.evaluate("accounts", leaf("customer.id_verified_date", "on_or_before", {"field": "opened_date"}), a)
    assert r.status == FAIL
    assert r.reasons == ["customer's ID verified date is 2024-02-01, but it must be on or before the opened date (2024-01-15)"]
    orphan = dict(a, customer_id="NOPE")
    assert ev.evaluate("accounts", leaf("customer.id_verified_date", "exists"), orphan).status == FAIL


# ---------------------------------------------------------------- combinations
def test_all_definite_failure_beats_missing(model, profile):
    c = cust(risk_rating=None, risk_rated_date=None)
    ev = ev_for(model, profile, customers=[c])
    cond = {"all": [leaf("risk_rating", "eq", "high"), leaf("status", "eq", "exited")]}
    assert ev.evaluate("customers", cond, c).status == FAIL
    cond = {"all": [leaf("risk_rating", "eq", "high"), leaf("status", "eq", "active")]}
    assert ev.evaluate("customers", cond, c).status == MISSING


def test_any_pass_then_missing_then_fail(model, profile):
    ev = ev_for(model, profile)
    c = cust(risk_rating=None)
    assert ev.evaluate("customers", {"any": [leaf("risk_rating", "eq", "high"), leaf("status", "eq", "active")]}, c).status == PASS
    assert ev.evaluate("customers", {"any": [leaf("risk_rating", "eq", "high"), leaf("status", "eq", "exited")]}, c).status == MISSING
    assert ev.evaluate("customers", {"any": [leaf("is_pep", "eq", True), leaf("status", "eq", "exited")]}, c).status == FAIL


def test_any_explains_with_the_branch_that_half_matched(model, profile):
    """A low-risk customer overdue for KYC is told about the low-risk cycle only."""
    tiers = {"any": [
        {"all": [leaf("risk_rating", "eq", r), leaf("last_kyc_review_date", "within_months", m)]}
        for r, m in (("high", 12), ("medium", 24), ("low", 36))]}
    c = cust(risk_rating="low", last_kyc_review_date=date(2023, 1, 1))
    r = ev_for(model, profile).evaluate("customers", tiers, c)
    assert r.status == FAIL and len(r.reasons) == 1 and "36 months" in r.reasons[0]


def test_not_keeps_missing_evidence(model, profile):
    ev = ev_for(model, profile)
    c = cust(risk_rating=None)
    assert ev.evaluate("customers", {"not": leaf("risk_rating", "eq", "high")}, c).status == MISSING
    r = ev.evaluate("customers", {"not": leaf("status", "eq", "active")}, c)
    assert r.status == FAIL and r.reasons[0].startswith("this must not be the case")


# ---------------------------------------------------------------- derived features
def txn(tid, when, ttype, amount, cid="C1", aid="A1", status="completed"):
    return dict(transaction_id=tid, timestamp=when, customer_id=cid, account_id=aid, type=ttype,
                direction="in" if ttype in ("transfer_in", "cash_deposit", "wire_in") else "out",
                amount=amount, status=status)


def test_structuring_count_and_24h_total(model, profile):
    txs = [txn("T1", datetime(2026, 11, 1, 10), "cash_deposit", 9000),
           txn("T2", datetime(2026, 11, 3, 10), "cash_deposit", 9500),
           txn("T3", datetime(2026, 11, 8, 10), "cash_deposit", 8500),   # T1 is exactly 7 days earlier: outside
           txn("T4", datetime(2026, 11, 8, 12), "cash_deposit", 7000),   # below the near-threshold band
           txn("T5", datetime(2026, 11, 9, 9), "transfer_out", 100)]
    ds = make_ds(model, transactions=txs, accounts=[], alerts=[], cases=[])
    compute_features(ds, profile, AS_OF)
    t = {x["transaction_id"]: x for x in txs}
    assert [t[k]["near_threshold"] for k in ("T1", "T2", "T3", "T4")] == [True, True, True, False]
    assert [t[k]["near_threshold_count_7d"] for k in ("T1", "T2", "T3")] == [1, 2, 2]
    assert t["T4"]["customer_total_24h"] == 15500        # T3 + T4
    assert t["T5"]["customer_total_24h"] == 15600        # T3 + T4 + T5 within 24 hours


def test_pass_through_ratio_window_and_status(model, profile):
    acct = dict(account_id="A1", customer_id="C1", product="current", opened_date=date(2025, 1, 1), status="active",
                closed_date=None)
    txs = [txn("T1", datetime(2026, 11, 10, 9), "wire_in", 10000),
           txn("T2", datetime(2026, 11, 12, 9), "wire_out", 6000),       # exactly 48h later: counted
           txn("T3", datetime(2026, 11, 12, 10), "wire_out", 3000),      # 49h later: not counted
           txn("T4", datetime(2026, 11, 11, 9), "wire_out", 2500, status="blocked"),  # blocked: not counted
           txn("T5", datetime(2026, 11, 20, 9), "transfer_in", 500),     # below min_single_inflow
           txn("T6", datetime(2026, 9, 1, 9), "wire_in", 20000)]         # older than 30 days
    ds = make_ds(model, transactions=txs, accounts=[acct], alerts=[], cases=[])
    compute_features(ds, profile, AS_OF)
    assert acct["inflow_30d"] == 10500
    assert acct["max_pass_through_ratio_48h"] == pytest.approx(0.6)


def test_days_to_decision_and_report(model, profile):
    alerts = [dict(alert_id="AL1", created_date=date(2026, 10, 1), decision_date=date(2026, 10, 11)),
              dict(alert_id="AL2", created_date=date(2026, 11, 1), decision_date=None)]
    cases = [dict(case_id="CS1", escalated_date=date(2026, 10, 1), report_filed_date=None)]
    ds = make_ds(model, transactions=[], accounts=[], alerts=alerts, cases=cases)
    compute_features(ds, profile, AS_OF)
    assert [a["days_to_decision"] for a in alerts] == [10, 27]
    assert cases[0]["days_to_report"] == 58
