"""Measurement used by every Phase 3 step: recall, precision, alert volume and the gate.

Everything here is plain Python on sets and lists so that each number can be
checked by hand. The unit of measure is up to the caller; Phase 3 uses the
customer (see config/phase3.yaml, measurement).
"""
from __future__ import annotations

from dataclasses import asdict, dataclass


def recall(caught: set, positives: set) -> float | None:
    """Share of the positives that were caught (None when there are no positives)."""
    return len(caught & positives) / len(positives) if positives else None


def precision(alerted_true: int, alerted_total: int) -> float | None:
    """Share of alerts that were on a truly suspicious unit."""
    return alerted_true / alerted_total if alerted_total else None


def alerts_per_1000(alerts: int, transactions: int) -> float | None:
    return 1000 * alerts / transactions if transactions else None


@dataclass
class CurvePoint:
    threshold: float
    alerts: int        # units scored at or above the threshold
    true_alerts: int   # of those, truly positive
    recall: float
    precision: float


def pr_curve(scores: dict, positives: set) -> list[CurvePoint]:
    """Precision and recall at every distinct score, highest threshold first.

    scores: unit -> score (higher = more suspicious). Units not scored can't be
    caught, but still count as positives they would miss.
    """
    order = sorted(scores.items(), key=lambda kv: -kv[1])
    points, n, hits, i = [], 0, 0, 0
    while i < len(order):
        thr = order[i][1]
        while i < len(order) and order[i][1] == thr:  # ties enter together
            n += 1
            hits += order[i][0] in positives
            i += 1
        points.append(CurvePoint(thr, n, hits, hits / len(positives) if positives else 0.0, hits / n))
    return points


def operating_point(curve: list[CurvePoint], min_recall: float) -> CurvePoint | None:
    """The highest threshold that still reaches the target recall (fewest alerts)."""
    for p in curve:
        if p.recall >= min_recall - 1e-12:
            return p
    return None


def threshold_for_budget(scores: list[float], budget: int) -> float:
    """The lowest score inside a budget of alerts: flagging score >= threshold gives at most `budget`.

    Ties at the boundary are left out rather than letting the budget be exceeded.
    """
    if budget <= 0 or not scores:
        return float("inf")
    ranked = sorted(scores, reverse=True)
    if budget >= len(ranked):
        return ranked[-1]
    thr = ranked[budget - 1]
    if ranked[budget] == thr:  # a tie would push the count over budget
        above = [s for s in ranked if s > thr]
        return min(above) if above else float("inf")
    return thr


@dataclass
class Measure:
    recall: float | None
    precision: float | None
    alerts_per_1000: float | None
    alerts: int
    transactions: int
    ml_only_recall: float | None = None   # for a candidate: share of the ML-only customers rules alone missed

    def to_dict(self) -> dict:
        return asdict(self)


def gate_check(candidate: Measure, baseline: Measure, targets: dict) -> dict:
    """Gate 3: as much recall as rules alone, fewer alerts, and the ML-only patterns caught."""
    need_recall = targets["min_recall_vs_baseline"] * (baseline.recall or 0.0)
    max_apk = (1 - targets["min_alert_reduction"]) * (baseline.alerts_per_1000 or 0.0)
    checks = {
        "recall": {"value": candidate.recall, "target": need_recall,
                   "passed": candidate.recall is not None and candidate.recall >= need_recall - 1e-12},
        "alerts_per_1000": {"value": candidate.alerts_per_1000, "target": max_apk,
                            "passed": candidate.alerts_per_1000 is not None and candidate.alerts_per_1000 <= max_apk + 1e-12},
        "ml_only_recall": {"value": candidate.ml_only_recall, "target": targets["min_ml_only_recall"],
                           "passed": candidate.ml_only_recall is not None
                           and candidate.ml_only_recall >= targets["min_ml_only_recall"] - 1e-12},
    }
    reduction = (1 - candidate.alerts_per_1000 / baseline.alerts_per_1000
                 if candidate.alerts_per_1000 is not None and baseline.alerts_per_1000 else None)
    return {"passed": all(c["passed"] for c in checks.values()), "checks": checks, "alert_reduction": reduction}


def average_precision(scores, labels) -> float:
    """Mean of the precision at each true item when items are taken in score order (ties together)."""
    import numpy as np
    scores, labels = np.asarray(scores, dtype=float), np.asarray(labels, dtype=float)
    pos = labels.sum()
    if pos == 0:
        return 0.0
    total, seen, hits = 0.0, 0, 0
    for s in np.unique(scores)[::-1]:
        m = scores == s
        seen += m.sum()
        new = labels[m].sum()
        hits += new
        total += new * hits / seen
    return float(total / pos)
