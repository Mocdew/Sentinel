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
