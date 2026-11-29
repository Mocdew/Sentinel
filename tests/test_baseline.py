"""Rules alone on a hand-built dataset, with every number worked out by hand.

Test window (days 76-90): 2026-11-13 to 2026-11-27. Validation: 2026-10-29 to 2026-11-12.

  C1  three near-threshold cash deposits 14-16 Nov: TM-01 fires on 16 Nov     structuring (test)
  C2  20,000 in on 20 Nov, 19,000 out next morning: TM-02 fires on 21 Nov     pass_through (test)
  C3  scenario alert on 22 Nov, no rule                                     mule_ring (test, ML-only)
  C4  nothing alerts                                                        circular_flow (test, ML-only)
  C5  ordinary customer: two same-day alerts (one unit), one more, one control-test alert (ignored)
  C6  house sale: TM-02 fires on 19 Nov                                     decoy (legitimate)
  C7  structuring in the validation window (TM-01 on 5 Nov)                 not in the test window
  C8  pattern completed on 12 Nov (validation) but alerted on 13 Nov (test)

Test window: 20 transactions; 7 alert units (C1, C2, C3, C5 x2, C6, C8); suspicious customers C1-C4.
  recall 3/4, precision 4/7 (C1, C2, C3 and C8 are suspicious), 350 alerts per 1,000,
  ML-only: C3 caught, C4 missed (1/2); decoys alerted 1 of 1.
"""
from datetime import date, datetime

import pytest

from amlengine.baseline import compute_baseline, load_baseline, pass_through_fire_time
from amlengine.config import DEFAULT_PHASE3, DEFAULT_POLICIES, DEFAULT_PROFILE, DEFAULT_SCHEMA
from tests.helpers import label, tx, write_dataset


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    custs = [{"customer_id": f"C{i}", "full_name": f"Person {i}"} for i in range(1, 9)]
    accts = [{"account_id": f"A{i}", "customer_id": f"C{i}"} for i in range(1, 9)]
    t = [
        tx("T01", "C1", "A1", "2026-11-14 10:00", "cash_deposit", 9000),
        tx("T02", "C1", "A1", "2026-11-15 10:00", "cash_deposit", 9000),
        tx("T03", "C1", "A1", "2026-11-16 10:00", "cash_deposit", 9000),
        tx("T04", "C2", "A2", "2026-11-20 10:00", "transfer_in", 20000),
        tx("T05", "C2", "A2", "2026-11-21 09:00", "transfer_out", 19000),
        tx("T06", "C3", "A3", "2026-11-20 09:00", "transfer_in", 3000),
        tx("T07", "C3", "A3", "2026-11-20 12:00", "transfer_out", 2900),
        tx("T08", "C4", "A4", "2026-11-18 09:00", "transfer_out", 1000),
        tx("T09", "C4", "A4", "2026-11-18 15:00", "transfer_in", 990),
        tx("T10", "C5", "A5", "2026-11-15 12:00", "card_payment", 50),
        tx("T11", "C5", "A5", "2026-11-12 23:00", "card_payment", 20),   # day 75: outside the window
        tx("T12", "C6", "A6", "2026-11-19 09:00", "transfer_in", 200000),
        tx("T13", "C6", "A6", "2026-11-19 15:00", "transfer_out", 195000),
        tx("T14", "C7", "A7", "2026-11-03 10:00", "cash_deposit", 9000),
        tx("T15", "C7", "A7", "2026-11-04 10:00", "cash_deposit", 9000),
        tx("T16", "C7", "A7", "2026-11-05 10:00", "cash_deposit", 9000),
        tx("T17", "C8", "A8", "2026-11-12 10:00", "card_payment", 20),
    ] + [tx(f"T2{d}", "C5", "A5", f"2026-11-{d} 12:00", "card_payment", 30) for d in range(20, 28)]
    alerts = [{"alert_id": "AL1", "created_date": "2026-11-15", "customer_id": "C5", "scenario": "large_cash"},
              {"alert_id": "AL2", "created_date": "2026-11-15", "customer_id": "C5", "scenario": "large_cash"},
              {"alert_id": "AL3", "created_date": "2026-11-25", "customer_id": "C5", "scenario": "unusual_volume"},
              {"alert_id": "AL4", "created_date": "2026-11-26", "customer_id": "C5", "scenario": "large_cash"},
              {"alert_id": "AL5", "created_date": "2026-11-22", "customer_id": "C3", "scenario": "rapid_movement"},
              {"alert_id": "AL6", "created_date": "2026-11-13", "customer_id": "C8", "scenario": "name_screening"}]
    truth = [{"alert_id": a["alert_id"], "truth": "legitimate", "label_id": "", "analyst_correct": "true",
              "split": "test", "control_test": "true" if a["alert_id"] == "AL4" else "false"} for a in alerts]
    labels = [
        label("L1", "structuring", "transactions", ["T03"], "2026-11-16", outcome="fail", policy="TM-01",
              check="near-threshold-deposits", split="test"),
        label("L2", "pass_through", "accounts", ["A2"], "2026-11-21", outcome="fail", policy="TM-02",
              check="inflows-not-passed-through", split="test"),
        label("L3", "mule_ring", "accounts", ["A3"], "2026-11-20", split="test"),
        label("L4", "circular_flow", "accounts", ["A4"], "2026-11-18", split="test"),
        label("L5", "decoy_property_sale", "accounts", ["A6"], "2026-11-19", truth="legitimate", outcome="fail",
              policy="TM-02", check="inflows-not-passed-through", split="test"),
        label("L6", "structuring", "transactions", ["T16"], "2026-11-05", outcome="fail", policy="TM-01",
              check="near-threshold-deposits", split="validation"),
        label("L7", "sanctions_name_variant", "customers", ["C8"], "2026-11-12", split="validation"),
    ]
    return write_dataset(tmp_path_factory.mktemp("base"),
                         {"customers": custs, "accounts": accts, "transactions": t, "alerts": alerts}, labels, truth)


def run(data, split=None):
    return compute_baseline(data_dir=data, policies_dir=DEFAULT_POLICIES, profile_path=DEFAULT_PROFILE,
                            schema_path=DEFAULT_SCHEMA, phase3_path=DEFAULT_PHASE3, split=split)


def test_baseline_by_hand(data):
    b = run(data)
    m = b["measure"]
    assert b["window"] == {"split": "test", "from": "2026-11-13", "to": "2026-11-27"}
    assert m["transactions"] == 20 and m["alerts"] == 7
    assert m["recall"] == pytest.approx(3 / 4)
    assert m["precision"] == pytest.approx(4 / 7)
    assert m["alerts_per_1000"] == pytest.approx(350.0)
    assert m["ml_only_recall"] == pytest.approx(1 / 2) and b["ml_only_missed"] == ["C4"]
    assert b["missed"] == ["C4"]
    assert b["decoys_alerted"] == 1 and b["decoy_customers"] == 1
    assert b["per_source"] == {"TM-01/near-threshold-deposits": 1, "TM-02/inflows-not-passed-through": 2,
                               "scenario:large_cash": 1, "scenario:name_screening": 1,
                               "scenario:rapid_movement": 1, "scenario:unusual_volume": 1}
    assert b["per_typology"]["mule_ring"] == {"customers": 1, "caught": 1, "recall": 1.0}
    assert b["rules"] == ["TM-01", "TM-02"] and b["includes_drafts"]


def test_validation_window_sees_the_other_side_of_the_edge(data):
    b = run(data, "validation")
    # C7's structuring (5 Nov) and C8 (pattern 12 Nov, alerted 13 Nov: outside this window)
    assert b["suspicious_customers"] == 2 and b["caught"] == 1 and b["missed"] == ["C8"]
    assert b["measure"]["transactions"] == 5 and b["measure"]["alerts"] == 1   # T11, T14-T17; TM-01 on C7


def test_baseline_file_is_tied_to_its_data(data, tmp_path):
    from amlengine.baseline import write_baseline
    b = run(data)
    out = write_baseline(b, tmp_path / "baseline.json", tmp_path / "audit.jsonl")
    assert load_baseline(out, b["hashes"]["data"])["measure"] == b["measure"]
    with pytest.raises(ValueError, match="different data"):
        load_baseline(out, {**b["hashes"]["data"], "transactions.csv": "0" * 64})
    assert "baseline_computed" in (tmp_path / "audit.jsonl").read_text()


def test_pass_through_fire_time():
    pt = {"window_hours": 48, "min_single_inflow": 1000, "max_out_ratio": 0.9}
    t = lambda h, d, a: {"timestamp": datetime(2026, 11, 20, 8) + __import__("datetime").timedelta(hours=h),
                         "direction": d, "amount": a, "status": "completed"}
    txs = [t(0, "in", 1000), t(10, "out", 500), t(20, "out", 450), t(30, "out", 100)]
    assert pass_through_fire_time(txs, date(2026, 11, 28), pt) == datetime(2026, 11, 21, 4)
    assert pass_through_fire_time(txs[:2], date(2026, 11, 28), pt) is None
