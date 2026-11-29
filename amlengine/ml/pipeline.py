"""Train or load a phase 3 model, flag a window, measure it, and write it into a run folder."""
from __future__ import annotations

import getpass
import json
from pathlib import Path

from ..audit import AuditLog
from ..baseline import load_baseline, transactions_in
from ..config import ROOT, DataModel, Phase3Config, Profile
from ..data import Dataset
from .flags import write_flags
from .measure import evaluate_flags, render_eval
from .store import latest, load_model
from .truth import load_truth


class ModelError(Exception):
    pass


def _baseline(cfg: Phase3Config, ds: Dataset) -> dict | None:
    path = ROOT / cfg.get("measurement.baseline_file")
    if not path.exists():
        return None
    try:
        return load_baseline(path, ds.file_hashes)
    except ValueError:
        return None


def run_model(kind: str, *, data_dir: Path, run_dir: Path, profile_path: Path, schema_path: Path, phase3_path: Path,
              audit: Path | None, retrain: bool = False, split: str = "test") -> str:
    cfg = Phase3Config.load(phase3_path)
    profile, model_def = Profile.load(profile_path), DataModel.load(schema_path)
    ds = Dataset.load(data_dir, model_def)
    truth = load_truth(data_dir, cfg)
    models_dir = ROOT / cfg.get("models_dir")
    if kind == "network":
        from . import network
        flags, _, best, meta = network.run(ds, cfg, truth.as_of, split)
        return _finish(kind, "Network analysis", cfg, ds, truth, run_dir, audit, split, flags, best, meta,
                       cfg.get("network.score.min_score"))
    if kind == "names":
        from . import names
        flags, _, best, meta, thr = names.run(ds, cfg, truth, split)
        return _finish("name_match", "Sanctions name matching", cfg, ds, truth, run_dir, audit, split, flags, best,
                       meta, thr)
    if kind == "anomaly":
        from . import anomaly as mod
    else:
        raise ModelError(f"unknown model {kind}")
    meta = None if retrain else latest(models_dir, kind)
    if meta is not None and meta.get("data_file_hashes") != ds.file_hashes:
        meta = None  # trained on other data: train afresh
    if meta is None:
        model, flags, extra = mod.run(ds, profile, cfg, truth.as_of, split=split)
        meta = mod.save(model, cfg, models_dir, ds, truth.as_of, audit)
    else:
        model = load_model(models_dir, meta)
        model, flags, extra = mod.run(ds, profile, cfg, truth.as_of, model=model, split=split)
    for f in flags:
        f.model = meta["name"]
    scores = extra["scores"]
    lo, hi = cfg.window(split, truth.as_of)
    win = scores[(scores["date"] >= lo) & (scores["date"] <= hi)]
    best = win.groupby("customer_id")["score"].max().to_dict()
    return _finish(kind, "Anomaly detection", cfg, ds, truth, run_dir, audit, split, flags, best, meta, model.threshold)


def _finish(kind, title, cfg, ds, truth, run_dir, audit, split, flags, best, meta, threshold) -> str:
    n_tx = transactions_in(ds, truth, split)
    ev = evaluate_flags(flags, truth, split, n_tx, best)
    summary = {"model": meta["name"], "sha256": meta["sha256"], "threshold": threshold, "window": ev["window"],
               "measure": ev["measure"]}
    paths = write_flags(run_dir, kind, flags, summary)
    text = render_eval(f"{title}: {meta['name']}", ev, _baseline(cfg, ds))
    (Path(run_dir) / f"{kind}_eval.md").write_text(text)
    (Path(run_dir) / f"{kind}_eval.json").write_text(json.dumps(ev, indent=2, default=str) + "\n")
    if audit:
        AuditLog(audit).record("ml_scoring_run", getpass.getuser(), {
            "model": meta["name"], "sha256": meta["sha256"], "run_dir": str(run_dir), "window": ev["window"],
            "flags": len(flags), "measure": ev["measure"], "outputs": {p.name: p.stat().st_size for p in paths.values()}})
    return text + f"\nWrote {len(flags)} flags to {paths['flags_json']} and {Path(run_dir) / f'{kind}_eval.md'}\n"


# ---------------------------------------------------------------- 3.5: prioritisation and ranking
QUEUE_SECTION = "## Ranked alert queue (test window)"
PRIORITY_SECTION = "## Priority of findings and flags"


def ml_flags_all(ds, profile, cfg, truth, models_dir, audit, retrain=False):
    """Anomaly, network and name-match flags over the whole history, and the anomaly model used."""
    from . import anomaly, names, network
    meta = None if retrain else latest(models_dir, "anomaly")
    if meta is not None and meta.get("data_file_hashes") != ds.file_hashes:
        meta = None
    if meta is None:
        model, aflags, _ = anomaly.run(ds, profile, cfg, truth.as_of, split=None)
        meta = anomaly.save(model, cfg, models_dir, ds, truth.as_of, audit)
    else:
        model, aflags, _ = anomaly.run(ds, profile, cfg, truth.as_of, model=load_model(models_dir, meta), split=None)
    for f in aflags:
        f.model = meta["name"]
    nv = network.config_version(cfg)
    nflags = network.to_flags(network.detect(ds, cfg), nv["name"], cfg.get("network.score.min_score"))
    cands = names.score_all(ds, cfg, truth.as_of)
    thr = names.choose_threshold(cands, truth, cfg.get("names.tune_windows"), cfg)
    mv = names.config_version(cfg)
    mflags = names.to_flags(cands, thr, mv["name"], truth.window("train")[0], truth.window("test")[1])
    versions = {"anomaly": {"name": meta["name"], "sha256": meta["sha256"], "threshold": model.threshold},
                "network": {**nv, "threshold": cfg.get("network.score.min_score")},
                "name_match": {**mv, "threshold": thr}}
    return model, {"anomaly": aflags, "network": nflags, "name_match": mflags}, versions


def run_ranking(*, data_dir: Path, run_dir: Path, profile_path: Path, schema_path: Path, phase3_path: Path,
                policies_dir: Path, audit: Path | None, retrain: bool = False, ibm_path: Path | None = None) -> dict:
    import csv
    from ..baseline import compute_baseline
    from ..policies import validate_policies
    from . import ranking
    from .flags import set_report_section
    from .store import save_model
    cfg = Phase3Config.load(phase3_path)
    profile, model_def = Profile.load(profile_path), DataModel.load(schema_path)
    ds = Dataset.load(data_dir, model_def)
    truth = load_truth(data_dir, cfg)
    policies, issues = validate_policies(policies_dir, model_def, profile)
    if issues:
        raise ModelError("policy files have problems; run `amlengine validate`")
    models_dir = ROOT / cfg.get("models_dir")
    anomaly_model, flags, versions = ml_flags_all(ds, profile, cfg, truth, models_dir, audit, retrain)
    all_flags = [f.to_dict() for fl in flags.values() for f in fl]
    base = {s: compute_baseline(data_dir=data_dir, policies_dir=policies_dir, profile_path=profile_path,
                                schema_path=schema_path, phase3_path=phase3_path, split=s) for s in ("validation", "test")}
    res = ranking.run(ds, profile, policies, cfg, truth, anomaly_model, all_flags, base)
    ranker = res["ranker"]
    meta = save_model(models_dir, "ranking", ranker, {
        "purpose": "Rank alerts and flags by how likely they are to be real, so analysts see those first",
        "method": "LightGBM on analyst decisions, isotonic calibration on validation, SHAP reasons",
        "settings": cfg.get("ranking"), "chosen": ranker.params, "cutoff": ranker.cutoff,
        "features": ranker.columns, "sources": ranker.sources, "grid": res["info"].get("grid"),
        "train_window": [d.isoformat() for d in cfg.window("train", truth.as_of)],
        "tuning_window": [d.isoformat() for d in cfg.window("validation", truth.as_of)],
        "uses_models": versions, "data_file_hashes": ds.file_hashes, "as_of": truth.as_of.isoformat(),
        "results": {s: r["measure"] for s, r in res["results"].items()},
        "test_average_precision": res["info"].get("test_average_precision")})
    if audit:
        AuditLog(audit).record("ml_model_trained", getpass.getuser(), {
            "model": meta["name"], "file": meta["file"], "sha256": meta["sha256"], "cutoff": ranker.cutoff,
            "uses_models": versions, "data_file_hashes": ds.file_hashes})
    # flags for the test window, by source
    lo, hi = cfg.window("test", truth.as_of)
    for source, fl in flags.items():
        mine = [f for f in fl if lo <= f.date <= hi]
        write_flags(run_dir, source, mine, {"model": versions[source]["name"], "sha256": versions[source]["sha256"],
                                            "threshold": versions[source]["threshold"]})
    # the ranked queue
    q = res["queue"]
    with (Path(run_dir) / "ranked_queue.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["rank", "customer_id", "source", "day", "probability", "above_cutoff", "reasons"])
        for i, r in enumerate(q.itertuples(), 1):
            w.writerow([i, r.customer_id, r.source, r.day, f"{r.probability:.4f}", r.above_cutoff, " | ".join(r.reasons)])
    # priorities for every rule finding and every test-window flag
    results = json.loads((Path(run_dir) / "results.json").read_text())
    an_best = {}
    for f in flags["anomaly"]:
        if lo <= f.date <= hi:
            an_best[f.customer_id] = max(an_best.get(f.customer_id, 0), f.score)
    scores = res["context"].anomaly_scores
    latest_day = hi
    for cid in {c["customer_id"] for c in ds.tables["customers"]}:
        v = scores.get((cid, latest_day))
        if v is not None and v == v:
            an_best[cid] = max(an_best.get(cid, 0), float(v))
    test_flags = [f.to_dict() for fl in flags.values() for f in fl if lo <= f.date <= hi]
    prio = ranking.prioritise(results["findings"], test_flags, ds, truth, an_best, cfg)
    with (Path(run_dir) / "priority.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["rank", "item", "kind", "customer_id", "severity", "priority", "breakdown", "message"])
        for i, p in enumerate(prio, 1):
            w.writerow([i, p["item"], p["kind"], p["customer_id"], p["severity"], p["priority"], p["breakdown"], p["message"]])
    ibm = ibm_check(ibm_path, cfg)
    ev = {"model": meta["name"], "sha256": meta["sha256"], "cutoff": ranker.cutoff, "chosen": ranker.params,
          "results": res["results"], "baseline": {s: {"measure": b["measure"], "ml_only_missed": len(b["ml_only_missed"])}
                                                  for s, b in base.items()},
          "test_average_precision": res["info"].get("test_average_precision"),
          "test_alerts_with_decisions": res["info"].get("test_alerts_with_decisions"),
          "queue_items_test": int(len(q)), "queue_above_cutoff": int(q["above_cutoff"].sum()),
          "uses_models": versions, "ibm": ibm, "grid": res["info"].get("grid")}
    (Path(run_dir) / "ranking_eval.json").write_text(json.dumps(ev, indent=2, default=str) + "\n")
    text = render_ranking(ev)
    (Path(run_dir) / "ranking_eval.md").write_text(text)
    set_report_section(run_dir, PRIORITY_SECTION, render_priority(prio))
    set_report_section(run_dir, QUEUE_SECTION, render_queue(q, ranker.cutoff, meta["name"]))
    if audit:
        AuditLog(audit).record("ml_scoring_run", getpass.getuser(), {
            "model": meta["name"], "sha256": meta["sha256"], "run_dir": str(run_dir),
            "uses_models": versions, "test": res["results"]["test"]["measure"]})
    return {"text": text, "eval": ev, "meta": meta, "result": res}


def ibm_check(path, cfg) -> dict:
    """Network detection on the IBM benchmark, if a copy is supplied. Accounts are the unit."""
    import os
    from ..benchmarks.ibm import load_ibm
    from .network import detect_on_transactions
    path = path or os.environ.get("AMLENGINE_IBM_PATH")
    data = load_ibm(path, limit=cfg.get("ibm.limit", 200_000)) if path else None
    if data is None:
        return {"available": False, "note": "IBM data not supplied (set AMLENGINE_IBM_PATH or --ibm): skipped"}
    found = detect_on_transactions(data.transactions, cfg)
    bad = {t["account_id"] for t in data.transactions if t["laundering"]}
    flagged = {a for s in found for a in s["accounts"]}
    return {"available": True, "rows": data.rows_read, "laundering_accounts": len(bad), "flagged_accounts": len(flagged),
            "recall": len(bad & flagged) / len(bad) if bad else None,
            "precision": len(bad & flagged) / len(flagged) if flagged else None,
            "note": "Network detection only: the IBM data has no customers, alerts or analyst decisions"}


def render_queue(q, cutoff: float, model: str, top: int = 30) -> str:
    out = [QUEUE_SECTION, "",
           f"Every alert, detection rule red flag and ML flag in the test window, most likely to be real first "
           f"(model `{model}`). Items at or above the cut-off ({cutoff:.3f}, chosen on the validation window) are "
           f"the ones to review: {int(q['above_cutoff'].sum())} of {len(q)}. The full list is in ranked_queue.csv.", ""]
    for i, r in enumerate(q.head(top).itertuples(), 1):
        mark = "" if r.above_cutoff else " (below cut-off)"
        out.append(f"{i}. **{r.customer_id}** · {r.source} · {r.day} · likelihood {r.probability:.2f}{mark}")
        out += [f"    - {x}" for x in r.reasons]
    return "\n".join(out) + "\n"


def render_priority(prio, top: int = 30) -> str:
    out = [PRIORITY_SECTION, "", "Priority = severity x 0.5 + customer risk x 0.3 + anomaly score x 0.2 (weights in "
           "config/phase3.yaml). The full list is in priority.csv.", "",
           "| # | Item | Customer | Priority | Breakdown |", "| ---: | --- | --- | ---: | --- |"]
    for i, p in enumerate(prio[:top], 1):
        out.append(f"| {i} | {p['item']} | {p['customer_id']} | {p['priority']:.2f} | {p['breakdown']} |")
    return "\n".join(out) + "\n"


def render_ranking(ev: dict) -> str:
    pct = lambda v: "-" if v is None else f"{100 * v:.1f}%"
    t, b = ev["results"]["test"]["measure"], ev["baseline"]["test"]["measure"]
    red = 1 - t["alerts_per_1000"] / b["alerts_per_1000"] if b["alerts_per_1000"] else None
    out = [f"# Alert ranking: {ev['model']}", "",
           f"Cut-off {ev['cutoff']:.3f}, chosen on the validation window as the fewest items that keep rules-alone "
           "recall and catch the agreed share of the ML-only patterns rules miss; then applied unchanged to test.", "",
           "| Test window | Rules alone | Rules + ML, ranked |", "| --- | ---: | ---: |",
           f"| Recall on suspicious customers | {pct(b['recall'])} | {pct(t['recall'])} |",
           f"| Precision | {pct(b['precision'])} | {pct(t['precision'])} |",
           f"| Alerts per 1,000 transactions | {b['alerts_per_1000']:.2f} | {t['alerts_per_1000']:.2f} |",
           f"| Alerts reviewed | {b['alerts']} | {t['alerts']} |",
           f"| ML-only customers rules missed, now caught | - | {ev['results']['test']['rules_missed_caught']} of "
           f"{ev['results']['test']['rules_missed']} ({pct(t['ml_only_recall'])}) |", "",
           f"Alert reduction against rules alone: **{pct(red)}**. Ranking quality on analysts' decisions the model "
           f"never saw (test): average precision {ev['test_average_precision']:.3f} over "
           f"{ev['test_alerts_with_decisions']} alerts.", "",
           "Validation (where the cut-off was chosen): recall "
           f"{pct(ev['results']['validation']['measure']['recall'])} against "
           f"{pct(ev['baseline']['validation']['measure']['recall'])} for rules alone, at "
           f"{ev['results']['validation']['measure']['alerts_per_1000']:.2f} against "
           f"{ev['baseline']['validation']['measure']['alerts_per_1000']:.2f} alerts per 1,000.", "",
           f"IBM benchmark: {ev['ibm']['note'] if not ev['ibm']['available'] else ev['ibm']}", "",
           "Chosen settings: " + ", ".join(f"{k} {v}" for k, v in ev["chosen"].items())]
    return "\n".join(out) + "\n"
