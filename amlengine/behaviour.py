"""Customer and account behaviour features for the Phase 3 models.

One row per entity per day: the state at the END of that day, built only from
transactions on or before it. Windows of N days cover the N days ending on the
row's date (d-N+1 .. d). Only completed payments count. Every feature is
defined in plain English under behaviour_features in schema/data_model.yaml.

These features feed models only; policies can't use them (rules stay separate).
"""
from __future__ import annotations

import warnings
from datetime import date, timedelta

import numpy as np
import pandas as pd

from .config import Profile

WINDOWS = (7, 30, 90)
CP_WINDOWS = (30, 90)
HR_WINDOWS = (30, 90)
Z_WEEKS, Z_MIN_WEEKS, Z_FLOOR, Z_CAP = 12, 4, 1.0, 10.0
AMOUNT_COUNT = ["in", "out", "cash_deposit", "cash_withdrawal", "cross_border"]


def _frame(ds) -> pd.DataFrame:
    tx = pd.DataFrame(ds.tables["transactions"])
    tx = tx[tx["status"] == "completed"].copy()
    tx["day"] = pd.to_datetime(tx["timestamp"]).dt.normalize()
    return tx


def _entities(ds, entity: str) -> pd.DataFrame:
    if entity == "accounts":
        a = pd.DataFrame(ds.tables["accounts"])
        return pd.DataFrame({"id": a["account_id"], "exists": pd.to_datetime(a["opened_date"])})
    c = pd.DataFrame(ds.tables["customers"])
    return pd.DataFrame({"id": c["customer_id"], "exists": pd.to_datetime(c["onboarded_date"])})


def build_features(ds, profile: Profile, entity: str = "customers", as_of: date | None = None,
                   dates: list[date] | None = None, history_days: int = 90) -> pd.DataFrame:
    """Feature table indexed by (entity id, date).

    as_of: the dataset's as-of date (default: its manifest). The history runs
    from as_of - history_days to as_of - 1. dates: the days to return (default:
    every day of the history); an entity only has rows from the day it exists.
    """
    if entity not in ("customers", "accounts"):
        raise ValueError("entity must be 'customers' or 'accounts'")
    if as_of is None:
        as_of = date.fromisoformat(ds.manifest["as_of"])
    key = "customer_id" if entity == "customers" else "account_id"
    hr = set(profile.lookup("$profile.high_risk_jurisdictions"))
    ents = _entities(ds, entity)
    tx = _frame(ds)
    if entity == "accounts":
        tx = tx[tx["account_id"].notna()]

    first_day = pd.Timestamp(as_of - timedelta(days=history_days))
    if len(tx):
        first_day = min(first_day, tx["day"].min())
    last_day = pd.Timestamp(as_of - timedelta(days=1))
    days = pd.date_range(first_day, last_day, freq="D")
    D, ids = len(days), list(ents["id"])
    E = len(ids)
    row = {e: i for i, e in enumerate(ids)}
    col = ((tx["day"] - first_day).dt.days).to_numpy()
    rix = tx[key].map(row).to_numpy()
    keep = ~pd.isna(rix) & (col >= 0) & (col < D)
    tx, col, rix = tx[keep], col[keep], rix[keep].astype(int)

    def daily(mask, values=None) -> np.ndarray:
        m = np.zeros((E, D))
        v = np.ones(mask.sum()) if values is None else values[mask]
        np.add.at(m, (rix[mask], col[mask]), v)
        return m

    amt = tx["amount"].to_numpy(dtype=float)
    is_in = (tx["direction"] == "in").to_numpy()
    kinds = {"in": is_in, "out": ~is_in, "cash_deposit": (tx["type"] == "cash_deposit").to_numpy(),
             "cash_withdrawal": (tx["type"] == "cash_withdrawal").to_numpy(),
             "cross_border": tx["cross_border"].astype(bool).to_numpy()}
    high_risk = tx["counterparty_country"].isin(hr).to_numpy()
    every = np.ones(len(tx), dtype=bool)

    def rolling(m: np.ndarray, w: int) -> np.ndarray:
        cs = np.cumsum(m, axis=1)
        out = cs.copy()
        out[:, w:] -= cs[:, :-w]
        return out

    feats: dict[str, np.ndarray] = {}
    daily_cache = {}
    for k, mask in kinds.items():
        daily_cache[f"{k}_amount"] = daily(mask, amt)
        daily_cache[f"{k}_count"] = daily(mask)
        for w in WINDOWS:
            feats[f"{k}_amount_{w}d"] = rolling(daily_cache[f"{k}_amount"], w)
            feats[f"{k}_count_{w}d"] = rolling(daily_cache[f"{k}_count"], w)

    # distinct counterparties (card merchants left out), per direction
    cp = tx["counterparty_account"].fillna("").astype(str)
    name = tx["counterparty_name"].fillna("").astype(str)
    cp_key = np.where(cp != "", "acct:" + cp, np.where(name != "", "name:" + name, ""))
    usable = (cp_key != "") & (tx["type"] != "card_payment").to_numpy()
    for direction, dmask in (("in", is_in), ("out", ~is_in)):
        sel = usable & dmask
        frame = pd.DataFrame({"r": rix[sel], "c": col[sel], "k": cp_key[sel]}).drop_duplicates()
        for w in CP_WINDOWS:
            diff = np.zeros((E, D + 1))
            for (r, _), g in frame.groupby(["r", "k"], sort=False):
                start = end = None
                for c in np.sort(g["c"].to_numpy()):
                    if end is not None and c <= end:      # still active: extend
                        end = c + w - 1
                        continue
                    if start is not None:
                        diff[r, start] += 1
                        diff[r, min(end, D - 1) + 1] -= 1
                    start, end = c, c + w - 1
                if start is not None:
                    diff[r, start] += 1
                    diff[r, min(end, D - 1) + 1] -= 1
            feats[f"{direction}_counterparties_{w}d"] = np.cumsum(diff, axis=1)[:, :D]

    # share of activity with FATF high-risk jurisdictions
    total_amt = daily(every, amt)
    hr_amt = daily(high_risk, amt)
    for w in HR_WINDOWS:
        tot, hra = rolling(total_amt, w), rolling(hr_amt, w)
        feats[f"high_risk_amount_share_{w}d"] = np.divide(hra, tot, out=np.zeros_like(tot), where=tot > 0)
    feats["high_risk_count_90d"] = rolling(daily(high_risk), 90)

    # deviation from the entity's own normal: this week vs. up to 12 earlier full weeks
    exists_col = ((ents["exists"] - first_day).dt.days).to_numpy()
    week_start_ok = np.maximum(exists_col, 0)   # an earlier week counts only if the entity existed all of it
    series = {"in_amount_7d_z": daily_cache["in_amount"], "out_amount_7d_z": daily_cache["out_amount"],
              "count_7d_z": daily(every)}
    weeks_used = np.zeros((E, D))
    for name_z, m in series.items():
        w7 = rolling(m, 7)
        z = np.full((E, D), np.nan)
        for d in range(D):
            cur = w7[:, d]
            prior, used = [], np.zeros(E)
            for k in range(1, Z_WEEKS + 1):
                end = d - 7 * k
                start = end - 6
                if start < 0:
                    break
                ok = week_start_ok <= start
                prior.append(np.where(ok, w7[:, end], np.nan))
                used += ok
            if not prior:
                continue
            p = np.vstack(prior)
            with warnings.catch_warnings():  # entities with no usable earlier week give NaN, as intended
                warnings.simplefilter("ignore", RuntimeWarning)
                mean, std = np.nanmean(p, axis=0), np.nanstd(p, axis=0)
            zz = (cur - mean) / np.maximum(std, Z_FLOOR)
            zz = np.clip(zz, -Z_CAP, Z_CAP)
            zz[used < Z_MIN_WEEKS] = np.nan
            z[:, d] = zz
            weeks_used[:, d] = used
        feats[name_z] = z
    feats["history_weeks"] = weeks_used

    # build the table: rows only from the day the entity exists
    want = pd.DatetimeIndex(pd.to_datetime(dates)) if dates is not None else days[days >= pd.Timestamp(as_of - timedelta(days=history_days))]
    cols = [days.get_loc(d) for d in want]
    names = list(feats)
    block = np.stack([feats[n][:, cols] for n in names], axis=-1)     # E x len(want) x F
    idx_e = np.repeat(np.arange(E), len(cols))
    idx_d = np.tile(np.arange(len(cols)), E)
    out = pd.DataFrame(block.reshape(E * len(cols), len(names)), columns=names)
    out.insert(0, "date", want[idx_d].date)
    out.insert(0, key, np.array(ids, dtype=object)[idx_e])
    exists = ents["exists"].to_numpy()[idx_e]
    out = out[exists <= want[idx_d]].reset_index(drop=True)
    for n in names:
        if "_count_" in n or "counterparties" in n or n in ("high_risk_count_90d", "history_weeks"):
            out[n] = out[n].round().astype(int)

    # age features
    d_ts = pd.to_datetime(out["date"])
    if entity == "accounts":
        opened = pd.to_datetime(out[key].map(dict(zip(ents["id"], ents["exists"]))))
        out["account_age_days"] = (d_ts - opened).dt.days
    else:
        onboard = pd.to_datetime(out[key].map(dict(zip(ents["id"], ents["exists"]))))
        out["customer_age_days"] = (d_ts - onboard).dt.days
        acc = pd.DataFrame(ds.tables["accounts"])
        acc["opened"] = pd.to_datetime(acc["opened_date"])
        acc["closed"] = pd.to_datetime(acc["closed_date"])
        merged = out[[key, "date"]].reset_index().merge(acc[["customer_id", "opened", "closed"]], on="customer_id", how="left")
        dd = pd.to_datetime(merged["date"])
        live = merged["opened"].notna() & (merged["opened"] <= dd)
        merged["open_now"] = live & (merged["closed"].isna() | (merged["closed"] > dd))
        merged["newest"] = merged["opened"].where(live)
        g = merged.groupby("index")
        out["open_accounts"] = g["open_now"].sum().reindex(out.index, fill_value=0).astype(int)
        newest = g["newest"].max().reindex(out.index)
        out["newest_account_age_days"] = (d_ts - newest).dt.days
    return out.set_index([key, "date"])


def feature_names(entity: str) -> list[str]:
    base = [f"{k}_{m}_{w}d" for k in AMOUNT_COUNT for w in WINDOWS for m in ("amount", "count")]
    base += [f"{d}_counterparties_{w}d" for d in ("in", "out") for w in CP_WINDOWS]
    base += [f"high_risk_amount_share_{w}d" for w in HR_WINDOWS] + ["high_risk_count_90d"]
    base += ["in_amount_7d_z", "out_amount_7d_z", "count_7d_z", "history_weeks"]
    base += ["account_age_days"] if entity == "accounts" else ["customer_age_days", "open_accounts",
                                                               "newest_account_age_days"]
    return base
