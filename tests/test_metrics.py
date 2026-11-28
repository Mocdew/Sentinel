"""Metrics, worked out by hand."""
import pytest

from amlengine.metrics import (Measure, alerts_per_1000, gate_check, operating_point, pr_curve, precision, recall,
                               threshold_for_budget)


def test_recall_precision_volume():
    # 3 suspicious customers, 7 clean; 4 alerts of which 2 on suspicious customers; 100 transactions
    positives = {"s1", "s2", "s3"}
    alerted = {"s1", "s2", "c1", "c2"}
    assert recall(alerted, positives) == pytest.approx(2 / 3)
    assert precision(2, 4) == 0.5
    assert alerts_per_1000(4, 100) == 40.0
    assert recall(alerted, set()) is None and precision(0, 0) is None and alerts_per_1000(3, 0) is None


def test_pr_curve_by_hand():
    scores = {"a": 0.9, "b": 0.8, "c": 0.8, "d": 0.5, "e": 0.1}
    positives = {"a", "c", "x"}  # x was never scored: it can't be caught
    curve = pr_curve(scores, positives)
    assert [(p.threshold, p.alerts, p.true_alerts) for p in curve] == [(0.9, 1, 1), (0.8, 3, 2), (0.5, 4, 2), (0.1, 5, 2)]
    assert [round(p.recall, 4) for p in curve] == [0.3333, 0.6667, 0.6667, 0.6667]
    assert [round(p.precision, 4) for p in curve] == [1.0, 0.6667, 0.5, 0.4]
    assert operating_point(curve, 0.6).threshold == 0.8   # the fewest alerts reaching 60% recall
    assert operating_point(curve, 0.9) is None


def test_threshold_for_budget():
    scores = [0.9, 0.7, 0.7, 0.4, 0.2]
    assert threshold_for_budget(scores, 1) == 0.9
    assert threshold_for_budget(scores, 2) == 0.9      # a tie at 0.7 would make 3: leave it out
    assert threshold_for_budget(scores, 3) == 0.7
    assert threshold_for_budget(scores, 10) == 0.2
    assert threshold_for_budget(scores, 0) == float("inf")


TARGETS = {"min_recall_vs_baseline": 1.0, "min_alert_reduction": 0.30, "min_ml_only_recall": 0.70}
BASE = Measure(recall=0.5, precision=0.2, alerts_per_1000=20.0, alerts=200, transactions=10_000)


def test_gate_passes_just_inside_the_targets():
    cand = Measure(recall=0.5, precision=0.4, alerts_per_1000=14.0, alerts=140, transactions=10_000, ml_only_recall=0.7)
    g = gate_check(cand, BASE, TARGETS)
    assert g["passed"] and g["alert_reduction"] == pytest.approx(0.30)


@pytest.mark.parametrize("change,failed", [
    ({"recall": 0.49}, "recall"),
    ({"alerts_per_1000": 14.01}, "alerts_per_1000"),
    ({"ml_only_recall": 0.69}, "ml_only_recall"),
])
def test_gate_fails_just_outside_each_target(change, failed):
    vals = {"recall": 0.5, "precision": 0.4, "alerts_per_1000": 14.0, "alerts": 140, "transactions": 10_000,
            "ml_only_recall": 0.7, **change}
    g = gate_check(Measure(**vals), BASE, TARGETS)
    assert not g["passed"]
    assert [k for k, c in g["checks"].items() if not c["passed"]] == [failed]
