"""Anomaly detection: outliers found with the right reasons, reproducible, train-only, budgeted, separate from rules."""
import hashlib
import json
from datetime import date, timedelta

import numpy as np
import pandas as pd
import pytest
import yaml

from amlengine.behaviour import feature_names
from amlengine.config import DEFAULT_PHASE3, DEFAULT_POLICIES, DEFAULT_PROFILE, DEFAULT_SCHEMA, DataModel, Phase3Config, Profile
from amlengine.ml import anomaly
from amlengine.ml.flags import MLFlag, write_flags

AS_OF = date(2026, 11, 28)
CFG = Phase3Config.load()
FEATS = feature_names("customers")


def table(n_customers=60, outliers=()):
    """Every customer-day of the 90-day history with ordinary values; outliers = (customer, date, feature, value)."""
    rng = np.random.default_rng(1)
    start = AS_OF - timedelta(days=90)
    rows = []
    for c in range(n_customers):
        for d in range(90):
            r = {"customer_id": f"C{c:03d}", "date": start + timedelta(days=d), "segment": "individual" if c % 4 else "business"}
            r.update({f: abs(rng.normal(100, 10)) for f in FEATS})
            rows.append(r)
    f = pd.DataFrame(rows)
    for cid, d, feat, v in outliers:
        f.loc[(f["customer_id"] == cid) & (f["date"] == d), feat] = v
    return f


def test_two_planted_outliers_score_high_with_the_right_reason():
    d = AS_OF - timedelta(days=5)
    # A real change moves related features together: a burst of cash deposits also raises the money
    # received and this week's z-score; many new payers also raise the number of payments.
    f = table(outliers=[("C001", d, "cash_deposit_amount_30d", 50_000), ("C001", d, "in_amount_30d", 50_000),
                        ("C001", d, "in_amount_7d_z", 400)] +
                       [("C002", d, "in_counterparties_30d", 400), ("C002", d, "in_count_30d", 400),
                        ("C002", d, "count_7d_z", 400)])
    model = anomaly.fit(f, CFG, AS_OF)
    f["score"] = model.score(f)
    out = f[f["date"] == d].set_index("customer_id")["score"]
    assert out["C001"] > 0.97 and out["C002"] > 0.97
    assert out.drop(["C001", "C002"]).median() < 0.9
    rows = f[(f["date"] == d) & f["customer_id"].isin(["C001", "C002"])]
    reasons = anomaly.explain(model, rows, f, 3)
    assert all(len(r) == 3 for r in reasons)
    assert any(r.startswith("Cash deposited in the last 30 days came to 50,000") for r in reasons[0])
    assert any(r.startswith("400 different parties paid this customer in the last 30 days") for r in reasons[1])


def test_training_never_sees_validation_or_test_rows():
    lo, hi = CFG.window("train", AS_OF)
    f = table()
    f.loc[f["date"] > hi, FEATS] = 1e9          # absurd values after the train window
    model = anomaly.fit(f, CFG, AS_OF)
    n_train = ((f["date"] >= lo) & (f["date"] <= hi)).groupby(f["segment"]).sum()
    assert {s: v["rows"] for s, v in model.segments.items()} == n_train.to_dict()
    assert all((v["medians"] < 1000).all() for v in model.segments.values())


def test_same_seed_same_scores_and_same_model_file(tmp_path):
    f = table()
    a, b = anomaly.fit(f, CFG, AS_OF), anomaly.fit(f, CFG, AS_OF)
    np.testing.assert_array_equal(a.score(f), b.score(f))
    import joblib
    joblib.dump(a, tmp_path / "a.joblib", compress=3)
    joblib.dump(b, tmp_path / "b.joblib", compress=3)
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    assert sha(tmp_path / "a.joblib") == sha(tmp_path / "b.joblib")


def test_dedupe_and_budget_by_hand():
    d0 = date(2026, 11, 1)
    rows = pd.DataFrame({"customer_id": ["A", "A", "A", "B", "C"],
                         "date": [d0, d0 + timedelta(days=3), d0 + timedelta(days=7), d0, d0],
                         "score": [0.99, 0.98, 0.97, 0.95, 0.90]})
    # A is flagged on day 0, not again until day 7: 2 flags for A
    assert list(anomaly.dedupe(rows, 7)["date"]) == [d0, d0 + timedelta(days=7), d0, d0]
    s = rows["score"].to_numpy()
    assert anomaly.threshold_for_budget(rows, s, 1, 7) == 0.98      # A days 0 and 3 make one flag
    assert anomaly.threshold_for_budget(rows, s, 2, 7) == 0.97      # A twice (days 0 and 7)
    assert anomaly.threshold_for_budget(rows, s, 3, 7) == 0.95      # + B
    assert anomaly.threshold_for_budget(rows, s, 0, 7) == float("inf")


def test_a_flag_must_have_a_reason():
    with pytest.raises(ValueError, match="no plain-English reason"):
        MLFlag("x", "anomaly", "customers", "C1", "C1", AS_OF, 0.9, 0.8, "m", [])


# ---------------------------------------------------------------- end to end on a generated dataset
@pytest.fixture(scope="module")
def e2e(tmp_path_factory):
    from amlengine.generator import generate
    from amlengine.ml.pipeline import run_model
    from amlengine.runner import run_assessment
    tmp = tmp_path_factory.mktemp("anom")
    generate(tmp / "data", Profile.load(), DataModel.load(), seed=7, as_of=AS_OF, n_customers=400)
    run, paths = run_assessment(data_dir=tmp / "data", policies_dir=DEFAULT_POLICIES, profile_path=DEFAULT_PROFILE,
                                schema_path=DEFAULT_SCHEMA, out_root=tmp / "reports", audit_path=tmp / "audit.jsonl",
                                include_drafts=True, run_id="run-a", actor="tester")
    before = {n: paths[n].read_bytes() for n in ("results", "findings")}
    cfg = yaml.safe_load(DEFAULT_PHASE3.read_text())
    cfg["models_dir"] = str(tmp / "models")
    cfg["measurement"]["baseline_file"] = str(tmp / "baseline.json")
    (tmp / "phase3.yaml").write_text(yaml.safe_dump(cfg))
    text = run_model("anomaly", data_dir=tmp / "data", run_dir=paths["results"].parent, profile_path=DEFAULT_PROFILE,
                     schema_path=DEFAULT_SCHEMA, phase3_path=tmp / "phase3.yaml", audit=tmp / "audit.jsonl")
    return tmp, paths, before, text


def test_flags_never_change_rule_results(e2e):
    _, paths, before, _ = e2e
    assert paths["results"].read_bytes() == before["results"]
    assert paths["findings"].read_bytes() == before["findings"]
    report = paths["report"].read_text()
    assert "## ML flags (for review and ranking only)" in report and "## Findings" in report
    assert report.index("## Findings") < report.index("## ML flags")


def test_every_flag_has_three_reasons_and_metrics_are_reported(e2e):
    tmp, paths, _, text = e2e
    flags = json.loads((paths["results"].parent / "ml_flags.json").read_text())["flags"]
    assert flags and all(f["source"] == "anomaly" and len(f["reasons"]) == 3 for f in flags)
    assert all(f["score"] >= f["threshold"] for f in flags)
    ev = json.loads((paths["results"].parent / "anomaly_eval.json").read_text())
    assert ev["window"]["split"] == "test" and ev["measure"]["alerts"] == len(flags)
    assert "decoy_family" in ev["decoys_by_type"] and ev["pr_curve"]
    assert "Recall on suspicious customers" in text


def test_model_hash_is_in_the_audit_log(e2e):
    from amlengine.audit import AuditLog
    tmp = e2e[0]
    meta = json.loads(next((tmp / "models").glob("anomaly-v1.json")).read_text())
    model_file = tmp / "models" / meta["file"]
    assert hashlib.sha256(model_file.read_bytes()).hexdigest() == meta["sha256"]
    events = [json.loads(l) for l in (tmp / "audit.jsonl").read_text().splitlines()]
    trained = [e for e in events if e["event"] == "ml_model_trained"]
    scored = [e for e in events if e["event"] == "ml_scoring_run"]
    assert trained[0]["details"]["sha256"] == meta["sha256"] and scored[0]["details"]["sha256"] == meta["sha256"]
    assert AuditLog(tmp / "audit.jsonl").verify()[0]
