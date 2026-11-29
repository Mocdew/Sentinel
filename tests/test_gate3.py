"""Gate 3 verdict: worked from a hand-made ranking result, passing and failing."""
import json

from amlengine.evaluate import gate3, render_gate3


def ranking_eval(tmp_path, apk, recall=0.5, missed_recall=0.8):
    m = lambda r, a, n, mo=None: {"recall": r, "precision": 0.5, "alerts_per_1000": a, "alerts": n,
                                  "transactions": 10_000, "ml_only_recall": mo}
    ev = {"cutoff": 0.9, "test_average_precision": 0.7, "ibm": {"available": False, "note": "not supplied"},
          "uses_models": {"ranking": {"name": "ranking-v1", "approval": {"status": "approved"}}},
          "results": {"test": {"measure": m(recall, apk, int(apk * 10), missed_recall), "caught": 5,
                               "suspicious_customers": 10, "rules_missed_caught": 4, "rules_missed": 5,
                               "decoys_alerted": 1, "decoy_customers": 4,
                               "window": {"from": "2026-11-13", "to": "2026-11-27"}}},
          "baseline": {"test": {"measure": m(0.5, 20.0, 200), "caught": 5, "suspicious_customers": 10,
                                "ml_only_missed": 5, "decoys_alerted": 3, "decoy_customers": 4,
                                "includes_drafts": False}}}
    (tmp_path / "ranking_eval.json").write_text(json.dumps(ev))
    return tmp_path


def test_gate3_passes_at_30_percent_fewer_alerts(tmp_path):
    g = gate3(ranking_eval(tmp_path, apk=14.0))
    assert g["verdict"]["passed"] and g["unapproved_models"] == []
    text = render_gate3(g)
    assert text.startswith("# Gate 3: PASSED") and "Test run" not in text and "at most 14.00 (30% fewer)" in text


def test_gate3_fails_and_says_by_how_much(tmp_path):
    g = gate3(ranking_eval(tmp_path, apk=15.0, missed_recall=0.6))
    assert not g["verdict"]["passed"]
    text = render_gate3(g)
    assert text.startswith("# Gate 3: FAILED")
    assert "alerts_per_1000 is 15.0 against a target of 14.0" in text and "ml_only_recall is 0.6 against a target of 0.7" in text


def test_no_gate3_without_an_ml_run(tmp_path):
    assert gate3(tmp_path) is None
