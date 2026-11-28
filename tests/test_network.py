"""Network analysis on small hand-built graphs, then L037 and L038 on a generated dataset."""
import time
from datetime import date

import pytest

from amlengine.config import DataModel, Phase3Config, Profile
from amlengine.data import Dataset
from amlengine.ml import network
from tests.helpers import tx, write_dataset

CFG = Phase3Config.load()


def build(tmp_path, txns, n=12, opened="2024-01-02", households=None, opened_by=None):
    custs = [{"customer_id": f"C{i}", "full_name": f"P{i}", "household_id": (households or {}).get(f"C{i}", "")}
             for i in range(1, n + 1)]
    accts = [{"account_id": f"A{i}", "customer_id": f"C{i}", "opened_date": (opened_by or {}).get(f"A{i}", opened)}
             for i in range(1, n + 1)]
    path = write_dataset(tmp_path, {"customers": custs, "accounts": accts, "transactions": txns})
    return Dataset.load(path, DataModel.load())


def move(tid, a, b, when, amount):
    """A payment between two of our accounts: recorded on both sides, like the bank's core system."""
    ca, cb = a.replace("A", "C"), b.replace("A", "C")
    return [tx(f"{tid}o", ca, a, when, "transfer_out", amount, counterparty_account=b),
            tx(f"{tid}i", cb, b, when, "transfer_in", amount, counterparty_account=a)]


def kinds(ds):
    return sorted(s["type"] for s in network.detect(ds, CFG))


def test_a_payment_between_our_accounts_is_one_edge(tmp_path):
    g = network.build_graph(build(tmp_path, move("T1", "A1", "A2", "2026-11-01 10:00", 500)))
    assert g.number_of_edges("A1", "A2") == 1 and g.number_of_edges("A2", "A1") == 0


def test_time_ordered_cycle_is_caught_and_explained(tmp_path):
    t = move("T1", "A1", "A2", "2026-11-01 10:00", 10000) + move("T2", "A2", "A3", "2026-11-02 10:00", 9800) \
        + move("T3", "A3", "A1", "2026-11-03 10:00", 9604)
    found = network.detect(build(tmp_path, t), CFG)
    assert [s["type"] for s in found] == ["cycle"]
    c = found[0]
    assert c["accounts"] == ["A1", "A2", "A3"] and c["customers"] == ["C1", "C2", "C3"]
    assert c["reasons"][0] == "A1 → A2 → A3 → A1 over 2 days: 10,000 out, 9,604 back (96%)"
    assert c["score"] == pytest.approx(0.6 + 0.1 + 0.1 + 0.1)   # back >= 95%, within 30 days, 10,000 moved
    flags = network.to_flags(found, "network-test", 0.6)
    assert [f.customer_id for f in flags] == ["C1", "C2", "C3"] and all(len(f.reasons) >= 3 for f in flags)


@pytest.mark.parametrize("why,txns", [
    ("a hop before the one it follows", move("T1", "A1", "A2", "2026-11-05 10:00", 10000)
     + move("T2", "A2", "A3", "2026-11-02 10:00", 9800) + move("T3", "A3", "A1", "2026-11-06 10:00", 9700)),
    ("a hop that loses 20%", move("T1", "A1", "A2", "2026-11-01 10:00", 10000)
     + move("T2", "A2", "A3", "2026-11-02 10:00", 8000) + move("T3", "A3", "A1", "2026-11-03 10:00", 7900)),
    ("more than 60 days to come back", move("T1", "A1", "A2", "2026-08-31 10:00", 10000)
     + move("T2", "A2", "A3", "2026-09-30 10:00", 9800) + move("T3", "A3", "A1", "2026-11-05 10:00", 9700)),
    ("a loan and its repayment (two hops)", move("T1", "A1", "A2", "2026-11-01 10:00", 5000)
     + move("T2", "A2", "A1", "2026-11-20 10:00", 5000)),
])
def test_not_a_cycle(tmp_path, why, txns):
    assert kinds(build(tmp_path, txns)) == [], why


def test_a_cycle_inside_one_household_scores_below_the_line(tmp_path):
    t = move("T1", "A1", "A2", "2026-11-01 10:00", 3000) + move("T2", "A2", "A3", "2026-11-09 10:00", 2900) \
        + move("T3", "A3", "A1", "2026-11-20 10:00", 2850)
    hh = {"C1": "H1", "C2": "H1", "C3": "H1"}
    assert kinds(build(tmp_path / "a", t)) == ["cycle"]
    assert kinds(build(tmp_path / "b", t, households=hh)) == []      # 0.7 x 0.3 < 0.6


def mule_hub(n_feeders, opened):
    t = []
    for i in range(2, 2 + n_feeders):
        t.append(tx(f"E{i}", f"C{i}", f"A{i}", "2026-11-03 09:00", "transfer_in", 2000, counterparty_account=f"XX{i}"))
        t += move(f"F{i}", f"A{i}", "A1", "2026-11-03 14:00", 1950)
    t.append(tx("W1", "C1", "A1", "2026-11-06 10:00", "wire_out", 0.95 * 1950 * n_feeders, counterparty_account="AE01",
                counterparty_country="AE", cross_border="true", screening_status="clear"))
    return t


def test_mule_hub_is_caught_with_its_feeders_in_order(tmp_path):
    new = {f"A{i}": "2026-10-25" for i in range(2, 6)}
    found = network.detect(build(tmp_path, mule_hub(4, new), opened_by=new), CFG)
    assert [s["type"] for s in found] == ["hub"]
    h = found[0]
    assert h["accounts"] == ["A1", "A2", "A3", "A4", "A5"]
    assert h["reasons"][0] == "4 accounts (4 new) paid 7,800 into A1 within 1 days"
    assert h["reasons"][1] == "A1 then wired 7,410 abroad (AE) 2 days after the last of them"
    assert h["score"] == pytest.approx(0.6 + 0.15)   # cross-border payout; under 5 feeders and 10,000


def test_established_accounts_paying_one_account_are_not_a_hub(tmp_path):
    # four long-standing customers with plenty of history each pay a club treasurer, who pays a venue
    t = []
    for i in range(2, 6):
        t += [tx(f"H{i}{k}", f"C{i}", f"A{i}", f"2026-10-{k + 1:02d} 12:00", "transfer_out", 40,
                 counterparty_account=f"SHOP{k}") for k in range(12)]
        t += move(f"F{i}", f"A{i}", "A1", "2026-11-03 14:00", 300)
    t.append(tx("P1", "C1", "A1", "2026-11-06 10:00", "transfer_out", 1150, counterparty_account="VENUE"))
    assert kinds(build(tmp_path, t)) == []


def test_payroll_fan_out_is_not_flagged(tmp_path):
    t = [tx("L1", "C1", "A1", "2026-10-27 09:00", "transfer_in", 60000, counterparty_account="CLIENT")]
    t += [tx(f"P{k}", "C1", "A1", "2026-10-30 10:00", "transfer_out", 2500, counterparty_account=f"STAFF{k}")
          for k in range(20)]
    assert kinds(build(tmp_path, t)) == []


# ---------------------------------------------------------------- the planted rings
@pytest.fixture(scope="module")
def generated(tmp_path_factory):
    from amlengine.generator import generate
    out = tmp_path_factory.mktemp("net")
    generate(out, Profile.load(), DataModel.load(), seed=7, as_of=date(2026, 11, 28), n_customers=400)
    return out


def test_l037_and_l038_are_found(generated):
    from amlengine.ml.truth import load_truth
    ds = Dataset.load(generated, DataModel.load())
    found = network.detect(ds, CFG)
    truth = load_truth(generated, CFG)
    for lid, kind in (("L037", "hub"), ("L038", "cycle")):
        accts = set(next(l for l in truth.labels if l["label_id"] == lid)["record_ids"].split(";"))
        assert any(s["type"] == kind and accts <= set(s["accounts"]) for s in found), lid
    flagged = {c for s in found for c in s["customers"]}
    rings = truth.labels_where(typologies=["mule_ring", "circular_flow"])
    assert sum(truth.customers_of(lb) <= flagged for lb in rings if lb["expected_outcome"] == "detect") >= 45
    assert not flagged & truth.legitimate_customers()          # no payroll, family or other decoy flagged


def test_full_dataset_runs_well_under_a_minute(tmp_path):
    from amlengine.generator import generate
    generate(tmp_path, Profile.load(), DataModel.load(), seed=42, as_of=date(2026, 11, 28))
    ds = Dataset.load(tmp_path, DataModel.load())
    t = time.perf_counter()
    network.detect(ds, CFG)
    assert time.perf_counter() - t < 60
