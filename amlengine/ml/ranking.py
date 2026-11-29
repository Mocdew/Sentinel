"""Prioritisation and alert ranking.

A. Priority: a transparent score for every rule finding and ML flag, from the
   policy (or flag) severity, the customer's risk rating and their anomaly score.
   Weights live in config; the breakdown is shown next to each item.

B. Ranking: a LightGBM model learns from the analysts' decisions in the alert
   history which alerts turn out to be real. Every alert, rule red flag and ML
   flag becomes a queue item (customer, source, day) and is scored with what was
   known the day before it: behaviour features, anomaly score, network patterns
   completed by then, sanctions-name similarity, recent rule red flags, and the
   alert's source. Trained on the train window, tuned and calibrated on
   validation, reported on test. The queue cut-off is chosen on validation as the
   fewest items that keep rules-alone recall, then applied unchanged to test.
"""
from __future__ import annotations

import itertools
import re
from collections import defaultdict
from copy import copy
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd

from ..baseline import AlertUnit, measure_units, rule_alert_units, scenario_alert_units, transactions_in
from ..behaviour import build_features, feature_names
from ..config import Phase3Config, Profile
from ..data import Dataset
from ..metrics import average_precision
from . import anomaly, names, network
from .reasons import sentence
from .truth import Truth

SEVERITY_ORDER = ["critical", "high", "medium", "low"]


# ---------------------------------------------------------------- A. priority
def priority(severity: str, risk: str | None, anomaly_score: float | None, cfg: Phase3Config) -> dict:
    p = cfg.get("priority")
    w = p["weights"]
    sev = p["severity_points"][severity]
    rk = p["risk_points"].get(risk or "missing", p["risk_points"]["missing"])
    an = anomaly_score or 0.0
    parts = {"severity": w["severity"] * sev, "customer_risk": w["customer_risk"] * rk, "anomaly": w["anomaly"] * an}
    total = sum(parts.values())
    return {"priority": round(total, 4), "breakdown": (
        f"severity {severity} {parts['severity']:.2f} + risk {risk or 'not rated'} {parts['customer_risk']:.2f} + "
        f"anomaly {an:.2f} x {w['anomaly']} = {parts['anomaly']:.2f}; total {total:.2f}")}


def prioritise(findings: list[dict], flags: list[dict], ds: Dataset, truth: Truth, anomaly_best: dict,
               cfg: Phase3Config) -> list[dict]:
    """Every rule finding and ML flag with its priority and the breakdown, highest first."""
    risk = {c["customer_id"]: c["risk_rating"] for c in ds.tables["customers"]}
    out = []
    for f in findings:
        cid = truth.owner.get(f["record_id"])
        out.append({"item": f"finding {f['finding_id']}", "kind": f["finding_type"], "customer_id": cid or "",
                    "severity": f["severity"], **priority(f["severity"], risk.get(cid), anomaly_best.get(cid), cfg),
                    "message": f["message"]})
    sev = cfg.get("priority.flag_severity")
    for f in flags:
        cid = f["customer_id"]
        out.append({"item": f"flag {f['flag_id']}", "kind": f"ml_{f['source']}", "customer_id": cid,
                    "severity": sev[f["source"]], **priority(sev[f["source"]], risk.get(cid), anomaly_best.get(cid), cfg),
                    "message": f["reasons"][0]})
    out.sort(key=lambda r: (-r["priority"], r["item"]))
    return out


# ---------------------------------------------------------------- B. context: what was known when
def cut(ds: Dataset, day: date) -> Dataset:
    """The dataset as it stood at the end of `day`: nothing later."""
    small = copy(ds)
    small.tables = dict(ds.tables)
    small.tables["transactions"] = [t for t in ds.tables["transactions"] if t["timestamp"].date() <= day]
    small.tables["accounts"] = [a for a in ds.tables["accounts"] if a["opened_date"] <= day]
    small.tables["customers"] = [c for c in ds.tables["customers"] if c["onboarded_date"] <= day]
    small.tables["alerts"] = [a for a in ds.tables["alerts"] if a["created_date"] <= day]
    small._index = {}
    return small


def causal_rule_fires(ds: Dataset, profile: Profile) -> list[tuple[str, date, str]]:
    """(customer, day, policy) for each detection rule red flag, judged only on payments up to that moment."""
    s = profile.lookup("$profile.structuring")
    lo, hi = s["band_low_pct"] * s["reference_threshold"], s["reference_threshold"]
    by_cust = defaultdict(list)
    by_acct = defaultdict(list)
    for t in ds.tables["transactions"]:
        by_cust[t["customer_id"]].append(t)
        if t["account_id"] and t["status"] == "completed":
            by_acct[t["account_id"]].append(t)
    out = []
    window = timedelta(days=s["window_days"])
    for cid, tx in by_cust.items():
        near = sorted((t["timestamp"] for t in tx if t["type"] == "cash_deposit" and lo <= t["amount"] < hi))
        for i, ts in enumerate(near):
            if sum(1 for e in near[: i + 1] if ts - e < window) > s["max_near_threshold_count"]:
                out.append((cid, ts.date(), "TM-01"))
    pt = profile.lookup("$profile.pass_through")
    owner = {a["account_id"]: a["customer_id"] for a in ds.tables["accounts"]}
    win = timedelta(hours=pt["window_hours"])
    for aid, tx in by_acct.items():
        tx.sort(key=lambda t: t["timestamp"])
        for inf in tx:
            if inf["direction"] != "in" or inf["amount"] < pt["min_single_inflow"]:
                continue
            total = 0.0
            for t in tx:
                if t["direction"] == "out" and inf["timestamp"] < t["timestamp"] <= inf["timestamp"] + win:
                    total += t["amount"]
                    if total / inf["amount"] >= pt["max_out_ratio"]:
                        inflow_30d = sum(x["amount"] for x in tx if x["direction"] == "in"
                                         and t["timestamp"] - timedelta(days=30) <= x["timestamp"] <= t["timestamp"])
                        if inflow_30d >= pt["min_inflow_30d"]:
                            out.append((owner[aid], t["timestamp"].date(), "TM-02"))
                        break
    return out


@dataclass
class Context:
    ds: Dataset
    profile: Profile
    cfg: Phase3Config
    as_of: date
    anomaly_model: anomaly.AnomalyModel
    behaviour: pd.DataFrame = None           # (customer_id, date) -> features
    anomaly_scores: pd.Series = None         # (customer_id, date) -> score
    name_static: dict = field(default_factory=dict)
    name_wires: dict = field(default_factory=dict)   # customer -> [(date, score)]
    rule_fires: dict = field(default_factory=dict)   # customer -> [(date, severity points)]
    _network: dict = field(default_factory=dict)     # day -> {customer: (score, type)}

    @classmethod
    def build(cls, ds, profile, cfg, as_of, model) -> "Context":
        ctx = cls(ds, profile, cfg, as_of, model)
        f = anomaly.customer_features(ds, profile, as_of)
        f["score"] = model.score(f)
        ctx.behaviour = f.set_index(["customer_id", "date"]).drop(columns=["segment", "score"])
        ctx.anomaly_scores = f.set_index(["customer_id", "date"])["score"]
        onboard = {c["customer_id"]: c["onboarded_date"] for c in ds.tables["customers"]}
        for c in names.score_all(ds, cfg, as_of):
            if c["kind"] == "customer":
                ctx.name_static[c["customer_id"]] = (onboard[c["customer_id"]], c["score"])
            else:
                ctx.name_wires.setdefault(c["customer_id"], []).append((c["date"], c["score"]))
        pts = cfg.get("priority.severity_points")
        sev = {"TM-01": "high", "TM-02": "high"}
        for cid, d, pol in causal_rule_fires(ds, profile):
            ctx.rule_fires.setdefault(cid, []).append((d, pts[sev[pol]]))
        return ctx

    def network_on(self, day: date) -> dict:
        """Network patterns completed by the end of `day`, found in the data as it stood then."""
        if day not in self._network:
            best = {}
            for s in network.detect(cut(self.ds, day), self.cfg):
                for c in s["customers"]:
                    if s["score"] > best.get(c, (0, ""))[0]:
                        best[c] = (s["score"], s["type"], s["date"])
            self._network[day] = best
        return self._network[day]


EXTRA = ["anomaly_score", "network_score", "network_cycle", "network_hub", "name_score", "rule_severity_30d"]


def src_col(source: str) -> str:
    """A model-safe column name for an alert source ('scenario:large_cash' -> 'src_scenario_large_cash')."""
    return "src_" + re.sub(r"[^A-Za-z0-9_]", "_", source)


def known_by(source: str, day: date) -> date:
    """The last day whose data an item may use. Behaviour comes from the day before; an ML flag or
    rule red flag also carries its own evidence, which is complete by the end of its own day."""
    return day if source.startswith("ml:") else day - timedelta(days=1)


def unit_features(units: pd.DataFrame, ctx: Context, sources: list[str]) -> pd.DataFrame:
    """One row per queue item, from what was known when it was raised (see known_by)."""
    look = timedelta(days=ctx.cfg.get("ranking.lookback_days"))
    feats = feature_names("customers")
    rows = []
    for u in units.itertuples():
        before = u.day - timedelta(days=1)
        key = (u.customer_id, before)
        r = ctx.behaviour.loc[key].to_dict() if key in ctx.behaviour.index else {f: np.nan for f in feats}
        signal_day = known_by(u.source, u.day)
        r["anomaly_score"] = float(ctx.anomaly_scores.get((u.customer_id, signal_day), np.nan))
        before = signal_day
        net = ctx.network_on(before).get(u.customer_id)
        recent = net is not None and net[2] >= u.day - look
        r["network_score"] = net[0] if recent else 0.0
        r["network_cycle"] = float(recent and net[1] == "cycle")
        r["network_hub"] = float(recent and net[1] == "hub")
        st = ctx.name_static.get(u.customer_id)
        wires = [s for d, s in ctx.name_wires.get(u.customer_id, []) if u.day - look <= d <= before]
        if st and st[0] <= before:
            r["name_score"] = max([st[1]] + wires)
        elif wires:
            r["name_score"] = max(wires)
        else:
            r["name_score"] = 0.0
        r["rule_severity_30d"] = max([p for d, p in ctx.rule_fires.get(u.customer_id, []) if u.day - look <= d <= u.day]
                                     or [0.0])
        for s in sources:
            r[src_col(s)] = float(u.source == s)
        rows.append(r)
    return pd.DataFrame(rows, index=units.index)[feats + EXTRA + [src_col(s) for s in sources]]


# ---------------------------------------------------------------- queue items and labels
def queue_items(ds: Dataset, profile: Profile, policies, truth: Truth, ml_flags: list[dict], cfg) -> pd.DataFrame:
    """Every alert unit rules alone would raise, plus every ML flag, one row per (customer, source, day)."""
    units = rule_alert_units(ds, profile, policies, truth.as_of, cfg.get("measurement.rules_alone.rule_kinds"))
    units += scenario_alert_units(ds, truth)
    for f in ml_flags:
        units.append(AlertUnit(f["customer_id"], f"ml:{f['source']}",
                               f["date"] if isinstance(f["date"], date) else date.fromisoformat(f["date"])))
    df = pd.DataFrame([u.__dict__ for u in set(units)]).sort_values(["day", "customer_id", "source"])
    df = df.rename(columns={"customer_id": "customer_id"}).reset_index(drop=True)
    df["family"] = np.where(df["source"].str.startswith("ml:"), "ml",
                            np.where(df["source"].str.startswith("scenario:"), "scenario", "rule"))
    # analyst decisions for scenario items (pending and control-test alerts left out)
    decided = defaultdict(list)
    for a in ds.tables["alerts"]:
        t = truth.alert_truth.get(a["alert_id"], {})
        if t.get("control_test") == "true" or a["decision"] == "pending":
            continue
        decided[(a["customer_id"], f"scenario:{a['scenario']}", a["created_date"])].append(a["decision"] == "suspicious")
    df["label"] = [float(any(decided[k])) if (k := (r.customer_id, r.source, r.day)) in decided else np.nan
                   for r in df.itertuples()]
    split = {}
    for s in ("train", "validation", "test"):
        lo, hi = truth.window(s)
        split.update({d: s for d in pd.date_range(lo, hi).date})
    df["split"] = df["day"].map(split)
    return df


# ---------------------------------------------------------------- the model
@dataclass
class Ranker:
    model: object
    calibrator: object
    columns: list[str]
    sources: list[str]
    params: dict
    cutoff: float | None = None

    def raw(self, X: pd.DataFrame) -> np.ndarray:
        return self.model.predict_proba(X[self.columns])[:, 1]

    def proba(self, X: pd.DataFrame) -> np.ndarray:
        return self.calibrator.predict(self.raw(X))

    def contributions(self, X: pd.DataFrame) -> np.ndarray:
        return self.model.predict_proba(X[self.columns], pred_contrib=True)[:, :-1]


def fit_ranker(X: pd.DataFrame, items: pd.DataFrame, cfg: Phase3Config, sources: list[str]) -> tuple[Ranker, dict]:
    import lightgbm as lgb
    from sklearn.isotonic import IsotonicRegression
    r = cfg.get("ranking")
    lab = items["label"].notna() & (items["family"] == "scenario")
    tr, va = lab & (items["split"] == "train"), lab & (items["split"] == "validation")
    cols = list(X.columns)
    grid = r["grid"]
    best, tried = None, []
    for leaves, trees, lr in itertools.product(grid["num_leaves"], grid["n_estimators"], grid["learning_rate"]):
        m = lgb.LGBMClassifier(num_leaves=leaves, n_estimators=trees, learning_rate=lr, random_state=r["seed"],
                               min_child_samples=r["min_child_samples"], subsample=1.0, colsample_bytree=1.0,
                               deterministic=True, force_row_wise=True, n_jobs=1, verbose=-1)
        m.fit(X.loc[tr, cols], items.loc[tr, "label"])
        ap = average_precision(m.predict_proba(X.loc[va, cols])[:, 1], items.loc[va, "label"].to_numpy())
        params = {"num_leaves": leaves, "n_estimators": trees, "learning_rate": lr}
        tried.append({**params, "validation_average_precision": round(ap, 4)})
        if best is None or ap > best[0] + 1e-12:
            best = (ap, m, params)
    _, model, params = best
    iso = IsotonicRegression(out_of_bounds="clip", y_min=0.0, y_max=1.0)
    iso.fit(model.predict_proba(X.loc[va, cols])[:, 1], items.loc[va, "label"])
    return Ranker(model, iso, cols, sources, params), {"grid": tried, "chosen": params,
                                                      "train_alerts": int(tr.sum()), "validation_alerts": int(va.sum())}


def missed_recall(units, missed: set, truth: Truth, split: str) -> float | None:
    """Share of the ML-only customers rules alone missed that these items catch."""
    lo, hi = truth.window(split)
    alerted = {u.customer_id for u in units if lo <= u.day <= hi}
    return len(alerted & missed) / len(missed) if missed else None


def choose_cutoff(items: pd.DataFrame, prob: np.ndarray, truth: Truth, split: str, need_recall: float,
                  n_tx: int, missed: set, need_missed: float) -> float:
    """The highest probability cut-off whose items in the window still meet both gate conditions."""
    m = (items["split"] == split).to_numpy()
    sub, p = items[m], prob[m]
    for thr in np.unique(p)[::-1]:
        units = [AlertUnit(r.customer_id, r.source, r.day) for r, keep in zip(sub.itertuples(), p >= thr) if keep]
        meas, _ = measure_units(units, truth, split, n_tx)
        mr = missed_recall(units, missed, truth, split)
        if (meas.recall or 0) >= need_recall - 1e-12 and (mr is None or mr >= need_missed - 1e-12):
            return float(thr)
    return 0.0


# ---------------------------------------------------------------- reasons
def _extra_sentence(feat: str, v: float, src: str | None = None) -> str:
    if feat == "anomaly_score":
        return f"Unusual behaviour for this customer's group (anomaly score {v:.2f})"
    if feat == "network_score":
        return (f"Part of a pattern found in the payment network (score {v:.2f})" if v > 0
                else "Not part of any pattern found in the payment network")
    if feat == "network_cycle":
        return "Money went round a circle of accounts that included this customer" if v else "No circular flow found"
    if feat == "network_hub":
        return "Linked to a hub account fed by new or pass-through accounts" if v else "No hub-and-feeder pattern found"
    if feat == "name_score":
        return (f"Name resembles a sanctions list entry (similarity {v:.2f})" if v >= 0.7
                else "Name is not close to any sanctions list entry")
    if feat == "rule_severity_30d":
        return "A detection rule fired on this customer in the last 30 days" if v > 0 else "No detection rule fired recently"
    if src:
        if src.startswith("scenario:"):
            return f"Raised by the {src[9:].replace('_', ' ')} scenario"
        if src.startswith("ml:"):
            return f"Raised by the {src[3:].replace('_', ' ')} model"
        return f"Raised by detection rule {src.split('/')[0]}"
    return feat


def explain(ranker: Ranker, X: pd.DataFrame, n: int) -> list[list[str]]:
    """Top n reasons per item (SHAP from LightGBM), each saying whether it raises or lowers the likelihood."""
    contrib = ranker.contributions(X)
    feats = set(feature_names("customers"))
    source_of = {src_col(x): x for x in ranker.sources}
    out = []
    for i, row in enumerate(contrib):
        order = np.argsort(-np.abs(row))
        reasons = []
        for j in order:
            feat = ranker.columns[j]
            v = X.iloc[i][feat]
            if feat.startswith("src_") and not v:
                continue  # "not raised by X" is no reason
            text = (sentence(feat, float(v), None, False, "customers") if feat in feats
                    else _extra_sentence(feat, float(v), source_of.get(feat)))
            reasons.append(f"{text} ({'raises' if row[j] > 0 else 'lowers'} the likelihood)")
            if len(reasons) == n:
                break
        out.append(reasons)
    return out


# ---------------------------------------------------------------- end to end
def run(ds: Dataset, profile: Profile, policies, cfg: Phase3Config, truth: Truth, anomaly_model, ml_flags: list[dict],
        baseline_by_split: dict, ranker: Ranker | None = None) -> dict:
    ctx = Context.build(ds, profile, cfg, truth.as_of, anomaly_model)
    items = queue_items(ds, profile, policies, truth, ml_flags, cfg)
    sources = sorted(items["source"].unique())
    X = unit_features(items, ctx, sources)
    info = {}
    if ranker is None:
        ranker, info = fit_ranker(X, items, cfg, sources)
    else:
        for s in ranker.sources:
            if src_col(s) not in X:
                X[src_col(s)] = 0.0
    prob = ranker.proba(X)
    items["probability"] = prob
    g = cfg.get("gate")
    n_val = transactions_in(ds, truth, "validation")
    need = g["min_recall_vs_baseline"] * (baseline_by_split["validation"]["measure"]["recall"] or 0)
    if ranker.cutoff is None:
        ranker.cutoff = choose_cutoff(items, prob, truth, "validation", need, n_val,
                                      set(baseline_by_split["validation"]["ml_only_missed"]), g["min_ml_only_recall"])
    results = {}
    for s in ("validation", "test"):
        n_tx = transactions_in(ds, truth, s)
        keep = (items["split"] == s) & (items["probability"] >= ranker.cutoff)
        units = [AlertUnit(r.customer_id, r.source, r.day) for r in items[keep].itertuples()]
        m, detail = measure_units(units, truth, s, n_tx)
        missed = set(baseline_by_split[s]["ml_only_missed"])
        m.ml_only_recall = missed_recall(units, missed, truth, s)   # gate measure: what rules alone missed
        lo, hi = truth.window(s)
        detail["rules_missed_caught"] = len({u.customer_id for u in units if lo <= u.day <= hi} & missed)
        detail["rules_missed"] = len(missed)
        results[s] = {"measure": m.to_dict(), **detail}
    test = items[items["split"] == "test"].copy()
    test = test.sort_values("probability", ascending=False)
    test["reasons"] = explain(ranker, X.loc[test.index], cfg.get("ranking.reasons"))
    test["above_cutoff"] = test["probability"] >= ranker.cutoff
    # how well the model ranks the analysts' decisions it never saw (test, scenario alerts)
    lab = test[test["label"].notna() & (test["family"] == "scenario")]
    info["test_average_precision"] = average_precision(lab["probability"].to_numpy(), lab["label"].to_numpy()) \
        if len(lab) else None
    info["test_alerts_with_decisions"] = int(len(lab))
    return {"ranker": ranker, "items": items, "X": X, "queue": test, "results": results, "info": info,
            "context": ctx}
