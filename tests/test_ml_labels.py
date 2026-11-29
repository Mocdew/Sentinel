"""Phase 3 labels: every new pattern, decoy and alert matches the data.

Each check re-derives the pattern straight from the CSV files, independently of
the generator: the planted label must describe what is actually in the data.
"""
import csv
import difflib
import re
import time
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest

from amlengine.config import DataModel, Phase3Config, Profile
from amlengine.generator import generate

AS_OF = date(2026, 11, 28)
LEGACY = [  # the original 46 labels: same order, typology, policy, check and outcome
    ("account_before_id_verification", "CDD-01", "fail")] * 3 + [
    ("missing_risk_rating", "CDD-02", "fail"), ("missing_risk_rating", "CDD-04", "insufficient_evidence")] * 3 + [
    ("linked_occasional_over_threshold", "CDD-03", "fail")] * 2 + [("kyc_refresh_overdue", "CDD-04", "fail")] * 5 + [
    ("pep_controls_missing", "PEP-01", "fail")] * 2 + [
    ("high_risk_country_no_edd", "HRC-01", "fail"), ("high_risk_country_txn_no_edd", "HRC-01", "fail"),
    ("high_risk_country_txn_before_edd", "HRC-01", "fail")] + [("customer_not_rescreened", "SAN-01", "fail")] * 4 + [
    ("wire_not_screened", "SAN-01", "fail")] * 2 + [("potential_match_released", "SAN-01", "fail")] + [
    ("incomplete_wire_information", "WIR-01", "fail")] * 4 + [("structuring", "TM-01", "fail")] * 2 + [
    ("pass_through", "TM-02", "fail")] * 2 + [
    ("mule_ring", "", "detect"), ("circular_flow", "", "detect"), ("sanctions_name_variant", "", "detect")] + [
    ("alert_decided_late", "STR-01", "fail")] * 2 + [
    ("alert_backlog", "STR-01", "fail"), ("suspicious_not_escalated", "STR-01", "fail"),
    ("report_filed_late", "STR-01", "fail"), ("report_not_filed", "STR-01", "fail"),
    ("short_record_retention", "REC-01", "fail")]


@pytest.fixture(scope="module")
def data(tmp_path_factory):
    out = tmp_path_factory.mktemp("ml")
    generate(out, Profile.load(), DataModel.load(), seed=7, as_of=AS_OF, n_customers=400)
    return out


def rows(data: Path, name: str) -> list[dict]:
    with (data / f"{name}.csv").open(newline="") as fh:
        return list(csv.DictReader(fh))


@pytest.fixture(scope="module")
def db(data):
    t = {n: rows(data, n) for n in ("customers", "accounts", "transactions", "alerts", "sanctions_entries")}
    t["labels"] = rows(data / "labels", "planted_cases")
    t["truth"] = rows(data / "labels", "alert_truth")
    for x in t["transactions"]:
        x["ts"] = datetime.fromisoformat(x["timestamp"])
        x["amt"] = float(x["amount"])
    t["acct"] = {a["account_id"]: a for a in t["accounts"]}
    t["cust"] = {c["customer_id"]: c for c in t["customers"]}
    t["txn"] = {x["transaction_id"]: x for x in t["transactions"]}
    t["by_acct"] = defaultdict(list)
    t["by_cust"] = defaultdict(list)
    for x in sorted(t["transactions"], key=lambda x: x["ts"]):
        if x["account_id"]:
            t["by_acct"][x["account_id"]].append(x)
        t["by_cust"][x["customer_id"]].append(x)
    t["entry"] = {e["entry_id"]: e for e in t["sanctions_entries"]}
    return t


def of(db, typology, outcome=None):
    return [lb for lb in db["labels"] if lb["typology"] == typology and (outcome is None or lb["expected_outcome"] == outcome)]


def ids(lb):
    return lb["record_ids"].split(";")


def edit_distance(a: str, b: str) -> int:
    """Damerau-Levenshtein (adjacent swaps count as one edit)."""
    d = [[0] * (len(b) + 1) for _ in range(len(a) + 1)]
    for i in range(len(a) + 1):
        d[i][0] = i
    for j in range(len(b) + 1):
        d[0][j] = j
    for i in range(1, len(a) + 1):
        for j in range(1, len(b) + 1):
            d[i][j] = min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] != b[j - 1]))
            if i > 1 and j > 1 and a[i - 1] == b[j - 2] and a[i - 2] == b[j - 1]:
                d[i][j] = min(d[i][j], d[i - 2][j - 2] + 1)
    return d[-1][-1]


def pass_through_flag(db, aid, profile) -> bool:
    """TM-02 re-derived: inflow_30d over the minimum and an inflow mostly sent on within the window."""
    pt = profile.lookup("$profile.pass_through")
    end = datetime.combine(AS_OF, datetime.min.time())
    since = end - timedelta(days=30)
    tx = [x for x in db["by_acct"][aid] if x["status"] == "completed"]
    if sum(x["amt"] for x in tx if x["direction"] == "in" and x["ts"] >= since) < pt["min_inflow_30d"]:
        return False
    for inf in tx:
        if inf["direction"] == "in" and inf["ts"] >= since and inf["amt"] >= pt["min_single_inflow"]:
            out = sum(x["amt"] for x in tx if x["direction"] == "out"
                      and inf["ts"] < x["ts"] <= inf["ts"] + timedelta(hours=pt["window_hours"]))
            if out / inf["amt"] >= pt["max_out_ratio"]:
                return True
    return False


# ---------------------------------------------------------------- the label file
def test_original_46_labels_unchanged(db):
    first = [(r["typology"], r["policy_id"], r["expected_outcome"]) for r in db["labels"][:46]]
    assert first == LEGACY
    assert [r["label_id"] for r in db["labels"][:46]] == [f"L{i:03d}" for i in range(1, 47)]


def test_split_follows_event_date_and_every_pattern_is_in_every_split(db):
    cfg = Phase3Config.load()
    for lb in db["labels"]:
        assert lb["split"] == cfg.split_of(date.fromisoformat(lb["event_date"]), AS_OF)
    for typology in ("mule_ring", "circular_flow", "sanctions_name_variant"):
        n = Counter(lb["split"] for lb in of(db, typology, "detect"))
        assert n["train"] >= 10 and n["validation"] >= 5 and n["test"] >= 5, (typology, n)
    for typology in ("structuring_evasive", "pass_through_evasive", "decoy_payroll", "decoy_family",
                     "decoy_namesake", "decoy_seasonal_cash", "decoy_group_collection"):
        assert len(of(db, typology)) >= 6


def test_counts_per_pattern(db):
    assert len(of(db, "mule_ring", "detect")) == 26          # L037 + 25 new
    assert len(of(db, "circular_flow")) == 26
    assert len(of(db, "sanctions_name_variant")) == 26
    assert len(of(db, "structuring")) == 12 and len(of(db, "pass_through")) == 10
    assert len(of(db, "structuring_evasive")) == 12 and len(of(db, "pass_through_evasive")) == 12
    decoys = [lb for lb in db["labels"] if lb["ground_truth"] == "legitimate"]
    assert 45 <= len(decoys) <= 60
    assert {(lb["policy_id"], lb["typology"]) for lb in decoys if lb["policy_id"]} == {
        ("TM-01", "decoy_seasonal_cash"), ("TM-02", "decoy_property_sale")}


# ---------------------------------------------------------------- suspicious patterns
def test_mule_rings(db):
    new = [lb for lb in of(db, "mule_ring", "detect") if lb["description"][0].isdigit()]
    assert len(new) == 25
    for lb in new:
        accts = ids(lb)
        n = int(lb["description"].split(" ")[0])
        hub = accts[0]
        feeders = {x["account_id"] for a in accts[1:] for x in db["by_acct"][a]
                   if x["type"] == "transfer_out" and x["counterparty_account"] == hub}
        assert len(feeders) == n and 3 <= n <= 10
        # each mule receives money from outside and forwards most of it within three days
        last_forward = None
        sent = 0.0
        for a in feeders:
            fwd = [x for x in db["by_acct"][a] if x["type"] == "transfer_out" and x["counterparty_account"] == hub][0]
            got = [x for x in db["by_acct"][a] if x["type"] == "transfer_in" and x["counterparty_account"]  # paid in from outside
                   and x["counterparty_account"] not in db["acct"] and fwd["ts"] - timedelta(days=6) <= x["ts"] < fwd["ts"]]
            assert got
            assert sum(x["amt"] for x in got) * 0.84 <= fwd["amt"]
            last_forward = max(last_forward or fwd["ts"], fwd["ts"])
            sent += fwd["amt"]
        # the hub (or its second hub) moves most of it on, after the forwards
        out = [x for a in accts[:2] for x in db["by_acct"][a] if x["direction"] == "out" and x["ts"] > last_forward
               and x["type"] in ("wire_out", "cash_withdrawal", "transfer_out") and x["amt"] > 400
               and (x["counterparty_account"] in accts or x["type"] != "transfer_out")]
        event = date.fromisoformat(lb["event_date"])
        assert 2 <= (event - last_forward.date()).days <= 17
        assert sum(x["amt"] for x in out if x["account_id"] == hub and x["ts"].date() <= event) >= 0.8 * sent


def test_circular_flows(db):
    for lb in of(db, "circular_flow"):
        ring = ids(lb)
        k = len(ring)
        assert 3 <= k <= 6
        t, first, prev = None, None, None
        for i in range(k):
            hop = [x for x in db["by_acct"][ring[i]] if x["type"] == "transfer_out"
                   and x["counterparty_account"] == ring[(i + 1) % k] and (t is None or x["ts"] > t)]
            assert hop, f"{lb['label_id']}: no hop {i}"
            h = hop[0]
            first = first or h["amt"]
            assert h["amt"] <= (prev or h["amt"]) + 0.01 and h["amt"] >= 0.75 * first
            mirror = [x for x in db["by_acct"][ring[(i + 1) % k]] if x["type"] == "transfer_in"
                      and x["counterparty_account"] == ring[i] and x["ts"] == h["ts"]]
            assert mirror and mirror[0]["amt"] == h["amt"]
            t, prev = h["ts"], h["amt"]


def test_sanctions_name_variants(db):
    exact = {n.lower() for e in db["sanctions_entries"] for n in [e["full_name"]] + [a for a in e["aliases"].split(";") if a]}
    kinds = Counter()
    for lb in of(db, "sanctions_name_variant"):
        if lb["entity"] == "customers":
            name = db["cust"][ids(lb)[0]]["full_name"]
        else:
            name = db["txn"][ids(lb)[0]]["counterparty_name"]
            assert db["txn"][ids(lb)[0]]["screening_status"] == "clear"
        assert name.lower() not in exact, lb["label_id"]
        m = re.search(r"Variant type: (\w+)\.", lb["description"])
        if not m:
            continue  # the original L039
        kind = m.group(1)
        kinds[kind] += 1
        entry = db["entry"][[x for x in lb["related_ids"].split(";") if x.startswith("S")][0]]
        got, want = name.lower().split(), entry["full_name"].lower().split()
        if kind == "typo":
            assert len(got) == len(want) and edit_distance(" ".join(got), " ".join(want)) == 1
        elif kind == "transliteration":
            assert len(got) == len(want) and difflib.SequenceMatcher(None, name.lower(), entry["full_name"].lower()).ratio() >= 0.6
        elif kind == "swapped_order":
            assert sorted(got) == sorted(want) and got != want
        elif kind == "dropped_middle":
            assert len(want) == 3 and got == [want[0], want[2]]
        elif kind == "alias_variant":
            aliases = [a.lower() for a in entry["aliases"].split(";") if a]
            assert any(edit_distance(" ".join(got), a) == 1 for a in aliases)
    assert set(kinds.values()) == {5}


def test_rule_caught_structuring_and_pass_through(db):
    profile = Profile.load()
    s = profile.lookup("$profile.structuring")
    lo, hi = s["band_low_pct"] * s["reference_threshold"], s["reference_threshold"]
    for lb in of(db, "structuring") + of(db, "decoy_seasonal_cash", "fail"):
        for t in ids(lb):
            assert db["txn"][t]["type"] == "cash_deposit" and lo <= db["txn"][t]["amt"] < hi
    for lb in of(db, "pass_through") + of(db, "decoy_property_sale") + of(db, "mule_ring", "fail"):
        assert pass_through_flag(db, ids(lb)[0], profile)


def test_evasive_patterns_stay_under_the_rules(db):
    profile = Profile.load()
    s = profile.lookup("$profile.structuring")
    lo, hi = s["band_low_pct"] * s["reference_threshold"], s["reference_threshold"]
    for lb in of(db, "structuring_evasive"):
        deposits = [x for c in ids(lb) for x in db["by_cust"][c] if x["type"] == "cash_deposit"]
        near = sorted((x for x in deposits if lo <= x["amt"] < hi), key=lambda x: x["ts"])
        by_c = defaultdict(list)
        for x in near:
            by_c[x["customer_id"]].append(x["ts"])
        for times in by_c.values():  # never more than the rule's limit in one window
            assert all(sum(1 for e in times if timedelta(0) <= t - e < timedelta(days=s["window_days"]))
                       <= s["max_near_threshold_count"] for t in times)
        if "rule's band" in lb["description"]:
            assert near == [] and len(deposits) >= 4 and max(x["amt"] for x in deposits) < lo
        else:
            assert len(near) >= 3
    for lb in of(db, "pass_through_evasive"):
        assert not pass_through_flag(db, ids(lb)[0], profile)


# ---------------------------------------------------------------- decoys
def test_payroll_decoys(db):
    for lb in of(db, "decoy_payroll"):
        outs = [x for x in db["by_acct"][ids(lb)[0]] if x["type"] == "transfer_out" and x["counterparty_account"]]
        per_day = defaultdict(set)
        for x in outs:
            per_day[x["ts"].date()].add(x["counterparty_account"])
        paydays = [d for d, payees in per_day.items() if len(payees) >= 10]
        assert len(paydays) >= 2 and all(d.weekday() == 4 for d in paydays)
        assert per_day[paydays[0]] == per_day[paydays[-1]]  # the same staff every time


def test_family_decoys(db):
    for lb in of(db, "decoy_family"):
        members = [db["cust"][c] for c in ids(lb)]
        assert len({m["household_id"] for m in members}) == 1 and members[0]["household_id"]
        assert len({m["full_name"].split(" ")[-1] for m in members}) == 1
        own = {a["account_id"] for a in db["accounts"] if a["customer_id"] in ids(lb)}
        moves = [x for c in ids(lb) for x in db["by_cust"][c] if x["type"] == "transfer_out" and x["counterparty_account"] in own]
        assert len(moves) >= 3


def test_namesake_decoys_differ_by_birth_date_or_country(db):
    by_name = {e["full_name"]: e for e in db["sanctions_entries"]}
    for lb in of(db, "decoy_namesake"):
        c = db["cust"][ids(lb)[0]]
        e = by_name[c["full_name"]]
        assert (c["date_of_birth"] != e["date_of_birth"]) or (c["country"] != e["country"])
        if "date of birth" in lb["description"]:
            assert c["date_of_birth"] and c["date_of_birth"] != e["date_of_birth"]
        if "country" in lb["description"]:
            assert c["country"] != e["country"]


def test_seasonal_and_group_collection_decoys(db):
    for lb in of(db, "decoy_seasonal_cash"):
        cid = ids(lb)[0] if lb["entity"] == "customers" else db["txn"][ids(lb)[0]]["customer_id"]
        assert db["cust"][cid]["customer_type"] == "business"
        end = date.fromisoformat(lb["event_date"])
        season = [x for x in db["by_cust"][cid] if x["type"] == "cash_deposit" and end - timedelta(days=42) < x["ts"].date() <= end]
        assert len(season) >= 6
    for lb in of(db, "decoy_group_collection"):
        tx = db["by_acct"][ids(lb)[0]]
        pay = [x for x in tx if x["type"] == "transfer_out" and x["counterparty_name"].endswith("Travel")][0]
        small = [x for x in tx if x["direction"] == "in" and x["amt"] <= 600 and pay["ts"] - timedelta(days=21) <= x["ts"] < pay["ts"]]
        assert len(small) >= 4 and pay["amt"] <= sum(x["amt"] for x in small) * 1.0 + 0.01


# ---------------------------------------------------------------- alert history
def test_alert_history(db):
    history = [r for r in db["truth"] if r["control_test"] == "false"]
    alerts = {a["alert_id"]: a for a in db["alerts"]}
    assert 1400 <= len(history) <= 2100
    real = [r for r in history if r["truth"] == "suspicious"]
    assert 0.10 <= len(real) / len(history) <= 0.20
    assert sum(alerts[r["alert_id"]]["decision"] == "pending" for r in history) == 10
    decided = [r for r in history if alerts[r["alert_id"]]["decision"] != "pending"]
    wrong = sum(r["analyst_correct"] == "false" for r in decided)
    assert 0.03 <= wrong / len(decided) <= 0.07
    labels = {lb["label_id"]: lb for lb in db["labels"]}
    owner = {a["account_id"]: a["customer_id"] for a in db["accounts"]}
    owner.update({t: x["customer_id"] for t, x in db["txn"].items()})
    for r in history:
        if r["truth"] == "suspicious" or r["label_id"]:
            lb = labels[r["label_id"]]
            assert lb["ground_truth"] == r["truth"]
            custs = {owner.get(x, x) for x in ids(lb) + lb["related_ids"].split(";")}
            a = alerts[r["alert_id"]]
            assert a["customer_id"] in custs
            assert a["created_date"] >= lb["event_date"]


def test_generation_is_fast_enough(tmp_path):
    t = time.perf_counter()
    generate(tmp_path, Profile.load(), DataModel.load(), seed=42, as_of=AS_OF)
    assert time.perf_counter() - t < 60
