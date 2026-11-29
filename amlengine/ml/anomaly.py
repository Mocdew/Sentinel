"""Anomaly detection: Isolation Forest on customer behaviour features.

- One model per segment (people, businesses), fitted on the train window only.
- Score 0-1: the share of training customer-days that look less unusual
  (0.97 = more unusual than 97% of what the model learned from).
- Threshold: chosen on the validation window so flags stay inside the alert
  budget in config; then applied unchanged to the test window.
- Each flag names the 3 features that drove its score (SHAP), in plain English.
"""
from __future__ import annotations

import getpass
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from ..audit import AuditLog
from ..behaviour import build_features, feature_names
from ..config import Phase3Config, Profile
from ..data import Dataset
from .flags import MLFlag
from .reasons import family, sentence
from .store import save_model

SEGMENT_NAME = {"individual": "people", "business": "businesses"}


def customer_features(ds: Dataset, profile: Profile, as_of: date) -> pd.DataFrame:
    f = build_features(ds, profile, "customers", as_of=as_of)
    ctype = {c["customer_id"]: c["customer_type"] for c in ds.tables["customers"]}
    f = f.reset_index()
    f["segment"] = f["customer_id"].map(ctype)
    return f


def _window(f: pd.DataFrame, cfg: Phase3Config, split: str, as_of: date) -> pd.DataFrame:
    lo, hi = cfg.window(split, as_of)
    return f[(f["date"] >= lo) & (f["date"] <= hi)]


@dataclass
class AnomalyModel:
    features: list[str]
    segments: dict          # segment -> {"forest", "medians", "train_scores", "usual"}
    threshold: float | None = None
    seed: int = 42

    def raw(self, seg: str, X: np.ndarray) -> np.ndarray:
        return -self.segments[seg]["forest"].score_samples(X)   # higher = more unusual

    def prepare(self, seg: str, rows: pd.DataFrame) -> np.ndarray:
        X = rows[self.features].astype(float).copy()
        return X.fillna(self.segments[seg]["medians"]).to_numpy()

    def score(self, rows: pd.DataFrame) -> np.ndarray:
        out = np.full(len(rows), np.nan)
        for seg in self.segments:
            m = (rows["segment"] == seg).to_numpy()
            if m.any():
                raw = self.raw(seg, self.prepare(seg, rows[m]))
                ref = self.segments[seg]["train_scores"]
                out[m] = np.searchsorted(ref, raw, side="right") / len(ref)
        return out


def fit(f: pd.DataFrame, cfg: Phase3Config, as_of: date) -> AnomalyModel:
    from sklearn.ensemble import IsolationForest
    a = cfg.get("anomaly")
    train = _window(f, cfg, "train", as_of)
    feats = list(a.get("features") or feature_names("customers"))
    unknown = set(feats) - set(feature_names("customers"))
    if unknown:
        raise ValueError(f"anomaly.features names unknown behaviour features: {sorted(unknown)}")
    segments = {}
    for seg in a["segments"]:
        rows = train[train["segment"] == seg]
        if len(rows) < 50:
            raise ValueError(f"too few {seg} training rows ({len(rows)}) for an anomaly model")
        medians = rows[feats].astype(float).median()
        X = rows[feats].astype(float).fillna(medians).to_numpy()
        forest = IsolationForest(n_estimators=a["n_estimators"], max_samples=min(a["max_samples"], len(X)),
                                 random_state=a["seed"]).fit(X)
        segments[seg] = {"forest": forest, "medians": medians, "train_scores": np.sort(-forest.score_samples(X)),
                         "usual": rows[feats].astype(float).median(), "rows": len(rows)}
    return AnomalyModel(feats, segments, seed=a["seed"])


def dedupe(rows: pd.DataFrame, days: int) -> pd.DataFrame:
    """Keep a customer's first flagged day, then skip the next days-1 days, and so on."""
    keep = []
    for _, g in rows.sort_values(["customer_id", "date"]).groupby("customer_id", sort=False):
        last = None
        for i, d in zip(g.index, g["date"]):
            if last is None or (d - last).days >= days:
                keep.append(i)
                last = d
    return rows.loc[keep]


def threshold_for_budget(rows: pd.DataFrame, scores: np.ndarray, budget: int, days: int) -> float:
    """Lowest threshold whose de-duplicated flags fit the budget (searched over the scores)."""
    cand = np.unique(scores[~np.isnan(scores)])[::-1]
    lo, hi, best = 0, len(cand) - 1, float("inf")
    while lo <= hi:   # flag counts grow as the threshold falls
        mid = (lo + hi) // 2
        n = len(dedupe(rows[scores >= cand[mid]], days))
        if n <= budget:
            best, lo = cand[mid], mid + 1
        else:
            hi = mid - 1
    return best


def explain(model: AnomalyModel, rows: pd.DataFrame, history: pd.DataFrame, n: int) -> list[list[str]]:
    """The n features that pushed each row's score up most, as sentences."""
    import shap
    out: list[list[str]] = [None] * len(rows)
    pos = {i: k for k, i in enumerate(rows.index)}
    hist = history.set_index(["customer_id", "date"]).sort_index()
    for seg, part in rows.groupby("segment"):
        explainer = shap.TreeExplainer(model.segments[seg]["forest"])
        sv = explainer.shap_values(model.prepare(seg, part))
        for (i, r), contrib in zip(part.iterrows(), sv):
            order = np.argsort(contrib)                # most negative = shortest path = most unusual
            sentences, used = [], set()
            for j in order:
                feat = model.features[j]
                if family(feat) in used or contrib[j] >= 0:
                    continue                           # one reason per feature family (not 7, 30 and 90 days)
                used.add(family(feat))
                if len(used) > n:
                    break
                own = _own_usual(hist, r["customer_id"], r["date"], feat)
                usual = own if own is not None else model.segments[seg]["usual"][feat]
                sentences.append(sentence(feat, float(r[feat]), usual, own is not None, SEGMENT_NAME.get(seg, seg)))
            if not sentences:  # never leave a flag without a reason
                feat = model.features[order[0]]
                sentences = [sentence(feat, float(r[feat]), model.segments[seg]["usual"][feat], False,
                                      SEGMENT_NAME.get(seg, seg))]
            out[pos[i]] = sentences
    return out


def _own_usual(hist: pd.DataFrame, cid: str, d: date, feat: str, min_rows: int = 14) -> float | None:
    """The customer's median for a feature over earlier days that don't overlap this window."""
    w = 7
    if feat.endswith("d") and feat.split("_")[-1][:-1].isdigit():
        w = int(feat.split("_")[-1][:-1])
    try:
        mine = hist.loc[cid, feat]
    except KeyError:
        return None
    earlier = mine[mine.index < d - timedelta(days=w)]
    return float(earlier.median()) if len(earlier) >= min_rows else None


def run(ds: Dataset, profile: Profile, cfg: Phase3Config, as_of: date, *, model: AnomalyModel | None = None,
        split: str | None = "test") -> tuple[AnomalyModel, list[MLFlag], dict]:
    """Fit (unless a model is given), set the threshold on validation, flag the chosen window."""
    a = cfg.get("anomaly")
    f = customer_features(ds, profile, as_of)
    model = model or fit(f, cfg, as_of)
    f["score"] = model.score(f)
    if model.threshold is None:
        val = _window(f, cfg, "validation", as_of)
        lo, hi = cfg.window("validation", as_of)
        n_tx = sum(1 for t in ds.tables["transactions"] if lo <= t["timestamp"].date() <= hi)
        budget = int(a["alert_budget_per_1000_txns"] * n_tx / 1000)
        model.threshold = threshold_for_budget(val, val["score"].to_numpy(), budget, a["dedupe_days"])
    rows = f if split is None else _window(f, cfg, split, as_of)   # None: the whole history
    hit = dedupe(rows[rows["score"] >= model.threshold], a["dedupe_days"])
    reasons = explain(model, hit, f, a["reasons"]) if len(hit) else []
    flags = [MLFlag(f"ANOM/{r.customer_id}/{r.date.isoformat()}", "anomaly", "customers", r.customer_id, r.customer_id,
                    r.date, round(float(r.score), 4), round(float(model.threshold), 4), "", why,
                    {"segment": r.segment})
             for r, why in zip(hit.itertuples(), reasons)]
    return model, flags, {"scores": f[["customer_id", "date", "segment", "score"]]}


def save(model: AnomalyModel, cfg: Phase3Config, models_dir: Path, ds: Dataset, as_of: date,
         audit: Path | None = None) -> dict:
    import sklearn
    meta = save_model(models_dir, "anomaly", model, {
        "purpose": "Flag customers whose recent behaviour is unusual for people or businesses like them",
        "method": "Isolation Forest per segment on behaviour features; SHAP reasons",
        "settings": cfg.get("anomaly"), "features": model.features, "threshold": model.threshold,
        "train_window": [d.isoformat() for d in cfg.window("train", as_of)],
        "threshold_window": [d.isoformat() for d in cfg.window("validation", as_of)],
        "train_rows": {s: v["rows"] for s, v in model.segments.items()},
        "data_file_hashes": ds.file_hashes, "as_of": as_of.isoformat(),
        "library_versions": {"scikit-learn": sklearn.__version__, "numpy": np.__version__, "pandas": pd.__version__}})
    if audit:
        AuditLog(audit).record("ml_model_trained", getpass.getuser(), {
            "model": meta["name"], "file": meta["file"], "sha256": meta["sha256"], "threshold": model.threshold,
            "data_file_hashes": ds.file_hashes})
    return meta
