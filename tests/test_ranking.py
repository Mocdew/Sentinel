"""Prioritisation and alert ranking: the formula by hand, no look-ahead, validation-only cut-off, reasons."""
import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
import yaml

from amlengine.config import DEFAULT_PHASE3, DEFAULT_POLICIES, DEFAULT_PROFILE, DEFAULT_SCHEMA, DataModel, Phase3Config, Profile
from amlengine.data import Dataset
from amlengine.ml import ranking

CFG = Phase3Config.load()
AS_OF = date(2026, 11, 28)


def test_priority_formula_by_hand():
    p = ranking.priority("critical", "high", 0.5, CFG)
    assert p["priority"] == pytest.approx(0.5 * 1.0 + 0.3 * 1.0 + 0.2 * 0.5)
    assert p["breakdown"] == "severity critical 0.50 + risk high 0.30 + anomaly 0.50 x 0.2 = 0.10; total 0.90"
    assert ranking.priority("medium", None, None, CFG)["priority"] == pytest.approx(0.25 + 0.3 * 0.6)


def test_a_missed_sanctions_screen_on_a_high_risk_customer_goes_to_the_top():
    from types import SimpleNamespace
    ds = SimpleNamespace(tables={"customers": [{"customer_id": "C1", "risk_rating": "high"},
                                               {"customer_id": "C2", "risk_rating": "low"}]})
    truth = SimpleNamespace(owner={"T1": "C1", "A2": "C2", "C2": "C2"})
    findings = [{"finding_id": "TM-02/x/A2", "finding_type": "red_flag", "severity": "high", "record_id": "A2",
                 "message": "pass-through"},
                {"finding_id": "SAN-01/wires-screened/T1", "finding_type": "breach", "severity": "critical",
                 "record_id": "T1", "message": "wire not screened"}]
    flags = [{"flag_id": "ANOM/C2", "source": "anomaly", "customer_id": "C2", "reasons": ["unusual"]}]
    out = ranking.prioritise(findings, flags, ds, truth, {"C2": 1.0}, CFG)
    assert out[0]["item"] == "finding SAN-01/wires-screened/T1"
    assert [o["priority"] for o in out] == sorted((o["priority"] for o in out), reverse=True)


def test_cutoff_is_chosen_on_validation_only():
    from types import SimpleNamespace
    days = {"validation": date(2026, 11, 1), "test": date(2026, 11, 20)}
    items = pd.DataFrame([{"customer_id": c, "source": "s", "day": days[sp], "split": sp}
                          for sp in ("validation", "test") for c in ("A", "B", "C")])
    lo_hi = {"validation": (date(2026, 10, 29), date(2026, 11, 12)), "test": (date(2026, 11, 13), date(2026, 11, 27))}
    truth = SimpleNamespace(window=lambda s: lo_hi[s], suspicious_customers=lambda s=None, t=None: {"A", "B"},
                            all_suspicious=lambda: {"A", "B"}, cfg=SimpleNamespace(get=lambda k: ["x"]),
                            legitimate_customers=lambda s=None: set())
    prob = np.array([0.9, 0.8, 0.1, 0.5, 0.5, 0.5])
    a = ranking.choose_cutoff(items, prob, truth, "validation", 1.0, 100, {"B"}, 0.7)
    prob[3:] = [0.0, 0.99, 0.01]                  # change only the test window
    assert ranking.choose_cutoff(items, prob, truth, "validation", 1.0, 100, {"B"}, 0.7) == a == 0.8


# ---------------------------------------------------------------- on a generated dataset
@pytest.fixture(scope="module")
def world(tmp_path_factory):
    from amlengine.generator import generate
    from amlengine.ml import anomaly
    from amlengine.ml.truth import load_truth
    tmp = tmp_path_factory.mktemp("rank")
    generate(tmp / "data", Profile.load(), DataModel.load(), seed=7, as_of=AS_OF, n_customers=400)
    ds = Dataset.load(tmp / "data", DataModel.load())
    model, *_ = anomaly.run(ds, Profile.load(), CFG, AS_OF, split="validation")
    return tmp, ds, model, load_truth(tmp / "data", CFG)


def test_no_feature_uses_information_from_after_the_item(world):
    tmp, ds, model, truth = world
    profile = Profile.load()
    full = ranking.Context.build(ds, profile, CFG, AS_OF, model)
    for day, source in ((date(2026, 10, 20), "scenario:large_cash"), (date(2026, 11, 18), "ml:network"),
                        (date(2026, 11, 22), "TM-01/near-threshold-deposits")):
        custs = sorted(c["customer_id"] for c in ds.tables["customers"] if c["onboarded_date"] < day - timedelta(days=2))[:40]
        units = pd.DataFrame({"customer_id": custs, "source": source, "day": day})
        a = ranking.unit_features(units, full, [source])
        past = ranking.Context.build(ranking.cut(ds, ranking.known_by(source, day) if source.startswith("ml:")
                                                 else day), profile, CFG, AS_OF, model)
        b = ranking.unit_features(units, past, [source])
        np.testing.assert_allclose(a.to_numpy(dtype=float), b.to_numpy(dtype=float), equal_nan=True, err_msg=source)


@pytest.fixture(scope="module")
def ranked(world):
    from amlengine.ml.pipeline import run_ranking
    from amlengine.runner import run_assessment
    tmp = world[0]
    _, paths = run_assessment(data_dir=tmp / "data", policies_dir=DEFAULT_POLICIES, profile_path=DEFAULT_PROFILE,
                              schema_path=DEFAULT_SCHEMA, out_root=tmp / "reports", audit_path=tmp / "audit.jsonl",
                              include_drafts=True, run_id="run-r", actor="tester")
    cfg = yaml.safe_load(DEFAULT_PHASE3.read_text())
    cfg["models_dir"] = str(tmp / "models")
    cfg["measurement"]["baseline_file"] = str(tmp / "baseline.json")
    (tmp / "phase3.yaml").write_text(yaml.safe_dump(cfg))
    before = paths["results"].read_bytes()
    out = run_ranking(data_dir=tmp / "data", run_dir=paths["results"].parent, profile_path=DEFAULT_PROFILE,
                      schema_path=DEFAULT_SCHEMA, phase3_path=tmp / "phase3.yaml", policies_dir=DEFAULT_POLICIES,
                      audit=tmp / "audit.jsonl")
    return tmp, paths, before, out


def test_ranked_queue_is_in_the_report_and_every_item_has_reasons(ranked):
    _, paths, before, out = ranked
    report = paths["report"].read_text()
    assert "## Ranked alert queue (test window)" in report and "## Priority of findings and flags" in report
    assert paths["results"].read_bytes() == before            # rule results untouched
    q = out["result"]["queue"]
    assert len(q) and all(len(r) == 3 for r in q["reasons"])
    assert q["probability"].between(0, 1).all() and q["probability"].is_monotonic_decreasing
    import csv
    rows = list(csv.DictReader((paths["results"].parent / "ranked_queue.csv").open()))
    assert len(rows) == len(q) and all(r["reasons"] for r in rows)


def test_comparison_numbers_and_model_hash(ranked):
    tmp, paths, _, out = ranked
    ev = json.loads((paths["results"].parent / "ranking_eval.json").read_text())
    for s in ("validation", "test"):
        assert ev["results"][s]["measure"]["recall"] is not None and ev["baseline"][s]["measure"]["recall"] is not None
    v = ev["results"]["validation"]["measure"]
    assert v["recall"] >= ev["baseline"]["validation"]["measure"]["recall"] - 1e-9   # the cut-off's promise, on validation
    assert ev["ibm"]["available"] is False
    meta = out["meta"]
    events = [json.loads(l) for l in (tmp / "audit.jsonl").read_text().splitlines()]
    assert any(e["event"] == "ml_model_trained" and e["details"]["sha256"] == meta["sha256"] for e in events)


def test_same_seed_same_ranker(world, ranked):
    tmp, ds, model, truth = world
    res = ranked[3]["result"]
    X, items = res["X"], res["items"]
    a, _ = ranking.fit_ranker(X, items, CFG, res["ranker"].sources)
    b, _ = ranking.fit_ranker(X, items, CFG, res["ranker"].sources)
    np.testing.assert_array_equal(a.proba(X), b.proba(X))


def test_ibm_check_runs_on_a_small_file(tmp_path):
    from amlengine.ml.pipeline import ibm_check
    from tests.test_ibm import ROWS
    f = tmp_path / "ibm.csv"
    f.write_text(ROWS)
    out = ibm_check(f, CFG)
    assert out["available"] and out["rows"] == 6 and out["laundering_accounts"] == 2   # both laundering rows are an account paying itself
