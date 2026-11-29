"""Model governance: cards, validation, approval in the card, refusal of unapproved models, drift, feedback."""
import json
import math
from datetime import date

import numpy as np
import pytest
import yaml

from amlengine.cli import main
from amlengine.config import DEFAULT_PHASE3, DataModel, Profile
from amlengine.ml import governance
from amlengine.ml.store import list_models

AS_OF = date(2026, 11, 28)


def test_psi_by_hand():
    e = np.arange(100) % 10                      # ten equal bins
    assert governance.psi(e, e, 10) == pytest.approx(0.0)
    a = np.zeros(50)                             # everything in the first bin
    want = (1 - 0.1) * math.log(1 / 0.1) + 9 * (1e-4 - 0.1) * math.log(1e-4 / 0.1)
    assert governance.psi(e, a, 10) == pytest.approx(want)


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    from amlengine.generator import generate
    tmp = tmp_path_factory.mktemp("gov")
    generate(tmp / "data", Profile.load(), DataModel.load(), seed=7, as_of=AS_OF, n_customers=400)
    cfg = yaml.safe_load(DEFAULT_PHASE3.read_text())
    cfg["models_dir"] = str(tmp / "models")
    cfg["governance"]["cards_dir"] = str(tmp / "cards")
    cfg["measurement"]["baseline_file"] = str(tmp / "baseline.json")
    (tmp / "phase3.yaml").write_text(yaml.safe_dump(cfg))
    common = ["--data", str(tmp / "data"), "--phase3", str(tmp / "phase3.yaml"), "--audit", str(tmp / "audit.jsonl")]
    for kind in governance.KINDS:
        assert main(["models", "build", kind] + common) == 0
    return tmp, common


def env(tmp):
    from amlengine.config import DEFAULT_POLICIES, DEFAULT_PROFILE, DEFAULT_SCHEMA
    return governance.load_env(data_dir=tmp / "data", policies_dir=DEFAULT_POLICIES, profile_path=DEFAULT_PROFILE,
                               schema_path=DEFAULT_SCHEMA, phase3_path=tmp / "phase3.yaml", audit=tmp / "audit.jsonl")


def sign(card, **changes):
    text = card.read_text()
    head, body = text[4:text.index("\n---", 4)], text[text.index("\n---", 4):]
    h = yaml.safe_load(head)
    h.update(changes)
    card.write_text("---\n" + yaml.safe_dump(h, sort_keys=False).strip() + body)


def test_every_model_has_a_card_and_a_validation_report(world):
    tmp, _ = world
    for kind in governance.KINDS:
        name = f"{kind}-v1"
        card = (tmp / "cards" / f"{name}.md").read_text()
        for part in ("## Purpose", "## Data used", "## Method", "## Settings", "## Test results", "## Known limits",
                     "## Sign-off", "| Owner |", "| Version |"):
            assert part in card, (kind, part)
        report = json.loads((tmp / "cards" / "validation" / f"{name}.json").read_text())
        assert report["verdict"] in ("passed", "failed") and report["checks"]
        assert governance.read_sign_off(tmp / "cards" / f"{name}.md")["status"] == "candidate"


def run_args(tmp, common, *extra):
    return ["assess", "--include-drafts", "--ml", "--out", str(tmp / "reports")] + common + list(extra)


def test_unapproved_models_are_refused_by_assess(world, capsys):
    tmp, common = world
    assert main(run_args(tmp, common)) == 2
    assert "no approved version" in capsys.readouterr().out
    assert not (tmp / "reports").exists()          # refused before anything ran


def test_approval_in_the_card_lets_assess_run_and_the_report_names_the_versions(world, capsys):
    tmp, common = world
    e = env(tmp)
    for kind in governance.KINDS:
        meta = list_models(e.models_dir, kind)[-1]
        assert governance.read_sign_off(tmp / "cards" / f"{meta['name']}.md")["validation"] == "passed", kind
        sign(tmp / "cards" / f"{meta['name']}.md", status="approved", approved_by="Model Owner", approved_on="2026-11-29")
    assert main(run_args(tmp, common)) == 0
    run_dir = sorted((tmp / "reports").glob("run-*"))[-1]
    report = (run_dir / "report.md").read_text()
    assert "## ML models used in this run" in report and "approved by Model Owner on 2026-11-29" in report
    assert "Test run." not in report.split("## ML models used in this run")[1].split("\n## ")[0]
    used = json.loads((run_dir / "ml_run.json").read_text())["models"]
    assert {v["name"] for v in used.values()} == {"anomaly-v1", "network-v1", "names-v1", "ranking-v1"}


@pytest.mark.parametrize("change,why", [({"sha256": "0" * 64}, "different model file"),
                                        ({"approved_by": None}, "without approved_by"),
                                        ({"validation": "failed"}, "not 'passed'")])
def test_a_bad_approval_is_refused(world, change, why):
    tmp, _ = world
    e = env(tmp)
    card = tmp / "cards" / "names-v1.md"
    saved = card.read_text()
    try:
        sign(card, status="approved", approved_by="Model Owner", approved_on="2026-11-29")
        sign(card, **change)
        meta = list_models(e.models_dir, "names")[0]
        assert any(why in p for p in governance.approval_problems(meta, e.cards_dir))
        with pytest.raises(governance.NotApproved):
            governance.resolve("names", e)
    finally:
        card.write_text(saved)


def test_feedback_and_retrain_build_a_candidate_without_replacing_the_approved_model(world, capsys):
    tmp, common = world
    alert = next(a for a in json.loads(json.dumps(env(tmp).ds.tables["alerts"], default=str)) if a["decision"] == "pending")
    data = ["--data", str(tmp / "data"), "--audit", str(tmp / "audit.jsonl")]
    assert main(["feedback", alert["alert_id"], "true_positive", "--note", "confirmed"] + data) == 0
    assert main(["feedback", "AL99999", "false_positive"] + data) == 2
    e = env(tmp)
    assert next(a for a in e.ds.tables["alerts"] if a["alert_id"] == alert["alert_id"])["decision"] == "suspicious"
    for kind in ("anomaly", "network", "names", "ranking"):   # make sure v1 of each is approved
        sign(tmp / "cards" / f"{kind}-v1.md", status="approved", approved_by="Model Owner", approved_on="2026-11-29")
    assert main(["models", "retrain", "ranking"] + common) == 0
    e = env(tmp)
    assert [m["name"] for m in list_models(e.models_dir, "ranking")] == ["ranking-v1", "ranking-v2"]
    assert governance.resolve("ranking", e)["name"] == "ranking-v1"        # still the approved one
    v2 = json.loads((tmp / "cards" / "validation" / "ranking-v2.json").read_text())
    assert v2["previous"] == "ranking-v1" and any("against ranking-v1" in c["name"] for c in v2["checks"])
    events = [json.loads(l)["event"] for l in (tmp / "audit.jsonl").read_text().splitlines()]
    assert {"analyst_feedback", "ml_model_built", "ml_model_validated", "ml_scoring_run"} <= set(events)


def test_drift_check_and_audit_log(world, capsys):
    tmp, common = world
    assert main(["models", "drift", "--out", str(tmp / "drift.md")] + common) == 0
    text = (tmp / "drift.md").read_text()
    assert text.startswith("# Drift check: ") and "| in_amount_30d |" in text and "Alerts per day" in text
    assert main(["audit-verify", "--audit", str(tmp / "audit.jsonl")]) == 0
