"""Behaviour features: hand-computed values on a tiny fixture, no look-ahead, every feature documented.

Fixture (as of 2026-11-28; history 30 Aug to 27 Nov). Customer C1 onboarded 25 Jul,
current account A1 opened 1 Aug, savings A2 opened 20 Oct. Checked on 27 Nov (d):

  T1  27 Nov  in   1,000 from X1             T7  23 Nov  card   50 at Grocer (no counterparty)
  T2  21 Nov  in     500 from X1  (d-6)      T8  22 Nov  out   700 to Y1, BLOCKED (ignored)
  T3  20 Nov  in     300 from X2  (d-7)      T9   1 Oct  in    800 from X3
  T4  25 Nov  cash deposit 2,000             T10 15 Sep  out   200 to "Landlord Z" (name only)
  T5  26 Nov  cash withdrawal 100            T11 10 Nov  A1 -> A2 600 (own savings)
  T6  24 Nov  wire out 4,000 to IR (high-risk, cross-border)
"""
from datetime import date, timedelta

import numpy as np
import pytest

from amlengine.behaviour import build_features, feature_names
from amlengine.config import DataModel, Profile
from amlengine.data import Dataset
from tests.helpers import tx, write_dataset

D = date(2026, 11, 27)


@pytest.fixture(scope="module")
def ds(tmp_path_factory):
    t = [
        tx("T1", "C1", "A1", "2026-11-27 10:00", "transfer_in", 1000, counterparty_account="X1"),
        tx("T2", "C1", "A1", "2026-11-21 10:00", "transfer_in", 500, counterparty_account="X1"),
        tx("T3", "C1", "A1", "2026-11-20 10:00", "transfer_in", 300, counterparty_account="X2"),
        tx("T4", "C1", "A1", "2026-11-25 09:00", "cash_deposit", 2000),
        tx("T5", "C1", "A1", "2026-11-26 09:00", "cash_withdrawal", 100),
        tx("T6", "C1", "A1", "2026-11-24 09:00", "wire_out", 4000, counterparty_account="IR99",
           counterparty_country="IR", cross_border="true", screening_status="clear"),
        tx("T7", "C1", "A1", "2026-11-23 12:00", "card_payment", 50, counterparty_name="Grocer"),
        tx("T8", "C1", "A1", "2026-11-22 12:00", "transfer_out", 700, counterparty_account="Y1", status="blocked"),
        tx("T9", "C1", "A1", "2026-10-01 10:00", "transfer_in", 800, counterparty_account="X3"),
        tx("T10", "C1", "A1", "2026-09-15 10:00", "transfer_out", 200, counterparty_name="Landlord Z"),
        tx("T11", "C1", "A1", "2026-11-10 10:00", "transfer_out", 600, counterparty_account="A2"),
        tx("T12", "C1", "A2", "2026-11-10 10:00", "transfer_in", 600, counterparty_account="A1"),
    ]
    path = write_dataset(tmp_path_factory.mktemp("beh"), {
        "customers": [{"customer_id": "C1", "full_name": "Test Person", "onboarded_date": "2026-07-25",
                       "id_verified_date": "2026-07-25"}],
        "accounts": [{"account_id": "A1", "customer_id": "C1", "opened_date": "2026-08-01"},
                     {"account_id": "A2", "customer_id": "C1", "product": "savings", "opened_date": "2026-10-20"}],
        "transactions": t})
    return Dataset.load(path, DataModel.load())


@pytest.fixture(scope="module")
def cust(ds):
    return build_features(ds, Profile.load(), "customers").loc[("C1", D)]


@pytest.fixture(scope="module")
def accts(ds):
    return build_features(ds, Profile.load(), "accounts")


def test_rolling_totals_and_counts(cust):
    expect = {"in_amount_7d": 3500, "in_count_7d": 3, "out_amount_7d": 4150, "out_count_7d": 3,   # T8 blocked
              "in_amount_30d": 4400, "in_count_30d": 5, "out_amount_30d": 4750, "out_count_30d": 4,
              "in_amount_90d": 5200, "in_count_90d": 6, "out_amount_90d": 4950, "out_count_90d": 5,
              "cash_deposit_amount_7d": 2000, "cash_deposit_count_7d": 1,
              "cash_withdrawal_amount_7d": 100, "cash_withdrawal_count_7d": 1,
              "cross_border_amount_7d": 4000, "cross_border_count_90d": 1}
    for k, v in expect.items():
        assert cust[k] == pytest.approx(v), k


def test_counterparties_leave_out_card_merchants(cust):
    assert cust["in_counterparties_30d"] == 3     # X1, X2, A1 (the cash deposit has no counterparty)
    assert cust["in_counterparties_90d"] == 4     # + X3
    assert cust["out_counterparties_30d"] == 2    # IR99, A2 (not the Grocer, not the blocked Y1)
    assert cust["out_counterparties_90d"] == 3    # + "Landlord Z" by name


def test_high_risk_share(cust):
    assert cust["high_risk_amount_share_30d"] == pytest.approx(4000 / 9150)
    assert cust["high_risk_amount_share_90d"] == pytest.approx(4000 / 10150)
    assert cust["high_risk_count_90d"] == 1


def test_ages(cust, accts):
    assert cust["customer_age_days"] == 125 and cust["open_accounts"] == 2 and cust["newest_account_age_days"] == 38
    assert accts.loc[("A1", D), "account_age_days"] == 118 and accts.loc[("A2", D), "account_age_days"] == 38
    assert accts.loc["A2"].index.min() == date(2026, 10, 20)  # no rows before the account existed


def test_z_scores(cust, accts):
    # customer: 11 earlier full weeks inside the history; incoming 3,500 this week vs weeks of 300, 600, 800
    assert cust["history_weeks"] == 11
    assert cust["in_amount_7d_z"] == 10.0                     # (3500 - 154.5) / 274.2 = 12.2, capped
    assert cust["count_7d_z"] == pytest.approx(6 - 5 / 11)    # spread 0.66 is below the floor of 1
    # savings account opened 20 Oct: exactly 4 earlier full weeks (0, 600, 0, 0); nothing came in this week
    a2 = accts.loc[("A2", D)]
    assert a2["history_weeks"] == 4
    assert a2["in_amount_7d_z"] == pytest.approx((0 - 150) / np.sqrt(600 ** 2 / 4 - 150 ** 2))
    assert np.isnan(accts.loc[("A2", date(2026, 11, 20)), "in_amount_7d_z"])   # only 3 earlier weeks


def test_every_feature_is_documented():
    import yaml
    from amlengine.config import DEFAULT_SCHEMA
    doc = yaml.safe_load(DEFAULT_SCHEMA.read_text())["behaviour_features"]["features"]
    documented = {"customers": set(), "accounts": set()}
    for name, spec in doc.items():
        names = [name.replace("{W}", str(w)) for w in spec["windows"]] if "windows" in spec else [name]
        for e in ([spec["entity"]] if "entity" in spec else ["customers", "accounts"]):
            documented[e].update(names)
        assert spec["definition"].strip()
    for e in documented:
        assert documented[e] == set(feature_names(e))


# ---------------------------------------------------------------- no look-ahead
@pytest.fixture(scope="module")
def full(tmp_path_factory):
    from amlengine.generator import generate
    out = tmp_path_factory.mktemp("lk")
    generate(out, Profile.load(), DataModel.load(), seed=5, as_of=date(2026, 11, 28), n_customers=150)
    return Dataset.load(out, DataModel.load())


def cut(ds: Dataset, day: date) -> Dataset:
    """The same dataset with everything after the end of `day` removed."""
    from copy import copy
    small = copy(ds)
    small.tables = dict(ds.tables)
    small.tables["transactions"] = [t for t in ds.tables["transactions"] if t["timestamp"].date() <= day]
    small.tables["accounts"] = [a for a in ds.tables["accounts"] if a["opened_date"] <= day]
    small.tables["customers"] = [c for c in ds.tables["customers"] if c["onboarded_date"] <= day]
    return small


@pytest.mark.parametrize("entity", ["customers", "accounts"])
def test_no_feature_uses_data_after_its_date(full, entity):
    profile = Profile.load()
    days = [date(2026, 9, 10), date(2026, 10, 14), date(2026, 11, 3), date(2026, 11, 20)]
    whole = build_features(full, profile, entity, dates=days)
    for d in days:
        past = build_features(cut(full, d), profile, entity, dates=[d])
        a = whole.xs(d, level="date").sort_index()
        b = past.xs(d, level="date").sort_index()
        assert list(a.index) == list(b.index)
        np.testing.assert_allclose(a.to_numpy(dtype=float), b.to_numpy(dtype=float), equal_nan=True, err_msg=str(d))


def test_a_later_payment_changes_nothing_before_it(ds):
    profile = Profile.load()
    before = build_features(ds, profile, "customers", dates=[date(2026, 11, 26)])
    ds2 = cut(ds, date(2026, 11, 27))
    ds2.tables["transactions"] = ds.tables["transactions"] + [dict(ds.tables["transactions"][0],
        transaction_id="TX", amount=99999.0, timestamp=ds.tables["transactions"][0]["timestamp"] + timedelta(minutes=5))]
    after = build_features(ds2, profile, "customers", dates=[date(2026, 11, 26)])
    np.testing.assert_allclose(before.to_numpy(dtype=float), after.to_numpy(dtype=float), equal_nan=True)


def test_full_dataset_is_fast(tmp_path):
    import time
    from amlengine.generator import generate
    generate(tmp_path, Profile.load(), DataModel.load(), seed=42, as_of=date(2026, 11, 28))
    big = Dataset.load(tmp_path, DataModel.load())
    t = time.perf_counter()
    build_features(big, Profile.load(), "customers")
    build_features(big, Profile.load(), "accounts")
    assert time.perf_counter() - t < 30
