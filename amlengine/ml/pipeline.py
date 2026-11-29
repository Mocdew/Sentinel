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


def run_ranking(*, data_dir: Path, run_dir: Path, profile_path: Path, schema_path: Path, phase3_path: Path,
                policies_dir: Path, audit: Path | None, retrain: bool = False, ibm_path: Path | None = None) -> dict:
    """Build new candidate versions of every model and run them into this run folder (exploration)."""
    from . import governance
    env = governance.load_env(data_dir=data_dir, policies_dir=policies_dir, profile_path=profile_path,
                              schema_path=schema_path, phase3_path=phase3_path, audit=audit)
    versions = {k: governance.build(k, env) for k in ("anomaly", "network", "names")}
    return run_with_versions(env, {**versions, "ranking": None}, run_dir, ibm_path=ibm_path)


def run_approved(*, data_dir: Path, run_dir: Path, profile_path: Path, schema_path: Path, phase3_path: Path,
                 policies_dir: Path, audit: Path | None, allow_candidates: bool = False, ibm_path=None) -> dict:
    """Run the approved version of every model (or, as a test, the newest candidates)."""
    from . import governance
    env = governance.load_env(data_dir=data_dir, policies_dir=policies_dir, profile_path=profile_path,
                              schema_path=schema_path, phase3_path=phase3_path, audit=audit)
    versions = resolve_all(env, allow_candidates)
    return run_with_versions(env, versions, run_dir, ibm_path=ibm_path)


def resolve_all(env, allow_candidates: bool) -> dict:
    from . import governance
    try:
        return {k: governance.resolve(k, env, allow_candidates) for k in governance.KINDS}
    except governance.NotApproved as exc:
        raise ModelError(str(exc)) from exc


def run_with_versions(env, versions: dict, run_dir: Path | None, ibm_path=None) -> dict:
    """Flags from the given anomaly, network and names versions, ranked by the given ranking version.

    versions["ranking"] None: fit a new ranking candidate on these flags and save it.
    """
    import csv
    from ..baseline import compute_baseline
    from . import governance, ranking
    from .flags import set_report_section
    from .store import save_model
    ds, cfg, truth = env.ds, env.cfg, env.truth
    flags = {"anomaly": governance.flags_for("anomaly", env, versions["anomaly"]),
             "network": governance.flags_for("network", env, versions["network"]),
             "name_match": governance.flags_for("names", env, versions["names"])}
    anomaly_model = load_model(env.models_dir, versions["anomaly"])
    all_flags = [f.to_dict() for fl in flags.values() for f in fl]
    base = {s: compute_baseline(data_dir=env.data_dir, policies_dir=env.policies_dir, profile_path=env.profile_path,
                                schema_path=env.schema_path, phase3_path=env.phase3_path, split=s)
            for s in ("validation", "test")}
    loaded = load_model(env.models_dir, versions["ranking"]) if versions["ranking"] else None
    res = ranking.run(ds, env.profile, env.policies, cfg, truth, anomaly_model, all_flags, base, ranker=loaded)
    ranker = res["ranker"]
    uses = {k: {"name": versions[k]["name"], "sha256": versions[k]["sha256"]} for k in ("anomaly", "network", "names")}
    if versions["ranking"] is None:
        meta = save_model(env.models_dir, "ranking", ranker, {
            "purpose": governance.PURPOSE["ranking"], "method": governance.METHOD["ranking"],
            "owner": cfg.get("governance.owners.ranking"), "status": "candidate",
            "settings": cfg.get("ranking"), "chosen": ranker.params, "cutoff": ranker.cutoff,
            "features": ranker.columns, "sources": ranker.sources, "grid": res["info"].get("grid"),
            "train_window": [d.isoformat() for d in cfg.window("train", truth.as_of)],
            "tuning_window": [d.isoformat() for d in cfg.window("validation", truth.as_of)],
            "uses_models": uses, "data_file_hashes": ds.file_hashes, "as_of": truth.as_of.isoformat()})
        if env.audit:
            AuditLog(env.audit).record("ml_model_built", getpass.getuser(), {
                "model": meta["name"], "file": meta["file"], "sha256": meta["sha256"], "cutoff": ranker.cutoff,
                "uses_models": uses})
        versions = {**versions, "ranking": meta}
    thresholds = {"anomaly": anomaly_model.threshold, "network": cfg.get("network.score.min_score"),
                  "name_match": load_model(env.models_dir, versions["names"])["threshold"]}
    used = {k: {"name": v["name"], "sha256": v["sha256"],
                "approval": v.get("approval", {"status": "candidate (just built: not approved)"})}
            for k, v in versions.items()}
    q = res["queue"]
    ev = {"model": versions["ranking"]["name"], "sha256": versions["ranking"]["sha256"], "cutoff": ranker.cutoff,
          "chosen": ranker.params, "results": res["results"],
          "baseline": {s: {"measure": b["measure"], "ml_only_missed": len(b["ml_only_missed"]),
                           "decoys_alerted": b["decoys_alerted"], "decoy_customers": b["decoy_customers"],
                           "caught": b["caught"], "suspicious_customers": b["suspicious_customers"],
                           "includes_drafts": b["includes_drafts"]} for s, b in base.items()},
          "test_average_precision": res["info"].get("test_average_precision"),
          "test_alerts_with_decisions": res["info"].get("test_alerts_with_decisions"),
          "queue_items_test": int(len(q)), "queue_above_cutoff": int(q["above_cutoff"].sum()),
          "uses_models": used, "ibm": ibm_check(ibm_path, cfg), "grid": res["info"].get("grid")}
    text = render_ranking(ev)
    out = {"versions": versions, "eval": ev, "result": res, "text": text, "meta": versions["ranking"]}
    if run_dir is None:
        return out
    run_dir = Path(run_dir)
    lo, hi = cfg.window("test", truth.as_of)
    src_kind = {"anomaly": "anomaly", "network": "network", "name_match": "names"}
    for source, fl in flags.items():
        v = versions[src_kind[source]]
        write_flags(run_dir, source, [f for f in fl if lo <= f.date <= hi],
                    {"model": v["name"], "sha256": v["sha256"], "threshold": thresholds[source]})
    with (run_dir / "ranked_queue.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["rank", "customer_id", "source", "day", "probability", "above_cutoff", "reasons"])
        for i, r in enumerate(q.itertuples(), 1):
            w.writerow([i, r.customer_id, r.source, r.day, f"{r.probability:.4f}", r.above_cutoff, " | ".join(r.reasons)])
    results = json.loads((run_dir / "results.json").read_text())
    an_best = {}
    for f in flags["anomaly"]:
        if lo <= f.date <= hi:
            an_best[f.customer_id] = max(an_best.get(f.customer_id, 0), f.score)
    scores = res["context"].anomaly_scores
    for cid in {c["customer_id"] for c in ds.tables["customers"]}:
        v = scores.get((cid, hi))
        if v is not None and v == v:
            an_best[cid] = max(an_best.get(cid, 0), float(v))
    test_flags = [f.to_dict() for fl in flags.values() for f in fl if lo <= f.date <= hi]
    prio = ranking.prioritise(results["findings"], test_flags, ds, truth, an_best, cfg)
    with (run_dir / "priority.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["rank", "item", "kind", "customer_id", "severity", "priority", "breakdown", "message"])
        for i, p in enumerate(prio, 1):
            w.writerow([i, p["item"], p["kind"], p["customer_id"], p["severity"], p["priority"], p["breakdown"], p["message"]])
    (run_dir / "ranking_eval.json").write_text(json.dumps(ev, indent=2, default=str) + "\n")
    (run_dir / "ranking_eval.md").write_text(text)
    (run_dir / "ml_run.json").write_text(json.dumps({"models": used}, indent=2, default=str) + "\n")
    set_report_section(run_dir, MODELS_SECTION, render_models(used))
    set_report_section(run_dir, PRIORITY_SECTION, render_priority(prio))
    set_report_section(run_dir, QUEUE_SECTION, render_queue(q, ranker.cutoff, versions["ranking"]["name"]))
    if env.audit:
        AuditLog(env.audit).record("ml_scoring_run", getpass.getuser(), {
            "run_dir": str(run_dir), "models": {k: {"name": v["name"], "sha256": v["sha256"]} for k, v in used.items()},
            "test": res["results"]["test"]["measure"]})
    return out


MODELS_SECTION = "## ML models used in this run"


def render_models(used: dict) -> str:
    out = [MODELS_SECTION, "", "| Model | Version | Hash | Approval |", "| --- | --- | --- | --- |"]
    for k, v in used.items():
        a = v.get("approval") or {}
        who = (f"approved by {a['approved_by']} on {a['approved_on']}" if a.get("status") == "approved"
               else a.get("status", "-"))
        out.append(f"| {k} | {v['name']} | `{v['sha256'][:12]}` | {who} |")
    if any((v.get("approval") or {}).get("status") != "approved" for v in used.values()):
        out += ["", "> **Test run.** At least one model is not approved, so the ML results above are a test, "
                "not something to act on."]
    return "\n".join(out) + "\n"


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
