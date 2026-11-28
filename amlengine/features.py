"""Derived features: values computed from the raw tables before rules run.

Each function implements one entry in schema/data_model.yaml derived_features,
using the windows and thresholds from the country profile. Windows are
"ending at" a moment and include it: (t - window, t].
"""
from __future__ import annotations

from bisect import bisect_right
from datetime import date, datetime, timedelta
from itertools import accumulate

from .config import Profile
from .data import Dataset


def _group(rows, key):
    out: dict = {}
    for r in rows:
        out.setdefault(r[key], []).append(r)
    return out


def transaction_features(ds: Dataset, profile: Profile, as_of: date) -> None:
    s = profile.lookup("$profile.structuring")
    lo, hi = s["band_low_pct"] * s["reference_threshold"], s["reference_threshold"]
    window = timedelta(days=s["window_days"])
    day = timedelta(hours=24)
    for txs in _group(ds.tables["transactions"], "customer_id").values():
        txs.sort(key=lambda t: t["timestamp"])
        times = [t["timestamp"] for t in txs]
        running = list(accumulate(t["amount"] for t in txs))
        near_times: list[datetime] = []
        for i, t in enumerate(txs):
            t["near_threshold"] = t["type"] == "cash_deposit" and lo <= t["amount"] < hi
            if t["near_threshold"]:
                near_times.append(t["timestamp"])
            # near-threshold deposits in (t - window, t], counted in time order
            start = bisect_right(near_times, t["timestamp"] - window)
            t["near_threshold_count_7d"] = len(near_times) - start
            # all of this customer's amounts in (t - 24h, t], including same-second ties
            last = bisect_right(times, t["timestamp"]) - 1
            first = bisect_right(times, t["timestamp"] - day)
            t["customer_total_24h"] = running[last] - (running[first - 1] if first > 0 else 0.0)


def account_features(ds: Dataset, profile: Profile, as_of: date) -> None:
    pt = profile.lookup("$profile.pass_through")
    window = timedelta(hours=pt["window_hours"])
    end = datetime.combine(as_of, datetime.min.time())
    since = end - timedelta(days=30)
    by_acct = _group((t for t in ds.tables["transactions"] if t["account_id"] and t["status"] == "completed"),
                     "account_id")
    for a in ds.tables["accounts"]:
        txs = sorted(by_acct.get(a["account_id"], []), key=lambda t: t["timestamp"])
        ins = [t for t in txs if t["direction"] == "in" and since <= t["timestamp"] < end]
        outs = [t for t in txs if t["direction"] == "out"]
        out_times = [t["timestamp"] for t in outs]
        out_sums = [0.0] + list(accumulate(t["amount"] for t in outs))
        a["inflow_30d"] = sum(t["amount"] for t in ins)
        best = 0.0
        for inf in ins:
            if inf["amount"] < pt["min_single_inflow"]:
                continue
            i = bisect_right(out_times, inf["timestamp"])               # strictly after the inflow
            j = bisect_right(out_times, inf["timestamp"] + window)      # up to and including the window end
            best = max(best, (out_sums[j] - out_sums[i]) / inf["amount"])
        a["max_pass_through_ratio_48h"] = best  # unrounded: rounding could flip a result at the limit


def alert_features(ds: Dataset, profile: Profile, as_of: date) -> None:
    for a in ds.tables["alerts"]:
        a["days_to_decision"] = ((a["decision_date"] or as_of) - a["created_date"]).days


def case_features(ds: Dataset, profile: Profile, as_of: date) -> None:
    for c in ds.tables["cases"]:
        c["days_to_report"] = ((c["report_filed_date"] or as_of) - c["escalated_date"]).days


# entity -> (features it provides, function)
FEATURES = {
    "transactions": ({"near_threshold", "near_threshold_count_7d", "customer_total_24h"}, transaction_features),
    "accounts": ({"inflow_30d", "max_pass_through_ratio_48h"}, account_features),
    "alerts": ({"days_to_decision"}, alert_features),
    "cases": ({"days_to_report"}, case_features),
}


def compute_features(ds: Dataset, profile: Profile, as_of: date) -> None:
    declared = {(e, f) for e, ent in ds.model.entities.items() for f, s in ent.fields.items() if s.derived}
    provided = {(e, f) for e, (fs, _) in FEATURES.items() for f in fs}
    if declared != provided:
        raise RuntimeError(f"derived features out of step with the data model: "
                           f"not implemented {sorted(declared - provided)}, not declared {sorted(provided - declared)}")
    for _, fn in FEATURES.values():
        fn(ds, profile, as_of)
