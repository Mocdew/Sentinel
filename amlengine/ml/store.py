"""Saved models: versioned files whose hashes go in the audit log."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

import joblib


def _sha(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def next_version(models_dir: Path, kind: str) -> int:
    found = [int(m.group(1)) for p in Path(models_dir).glob(f"{kind}-v*.json")
             if (m := re.fullmatch(rf"{re.escape(kind)}-v(\d+)\.json", p.name))]
    return max(found, default=0) + 1


def save_model(models_dir: Path, kind: str, obj, meta: dict) -> dict:
    """Write <kind>-v<N>-<sha8>.joblib and <kind>-v<N>.json (metadata). Returns the metadata."""
    models_dir = Path(models_dir)
    models_dir.mkdir(parents=True, exist_ok=True)
    version = next_version(models_dir, kind)
    tmp = models_dir / f".{kind}-v{version}.tmp"
    joblib.dump(obj, tmp, compress=3)
    sha = _sha(tmp)
    path = models_dir / f"{kind}-v{version}-{sha[:8]}.joblib"
    tmp.rename(path)
    meta = {**meta, "kind": kind, "version": version, "name": f"{kind}-v{version}", "file": path.name, "sha256": sha,
            "status": meta.get("status", "candidate")}
    (models_dir / f"{kind}-v{version}.json").write_text(json.dumps(meta, indent=2, default=str) + "\n")
    return meta


def list_models(models_dir: Path, kind: str) -> list[dict]:
    out = []
    for p in sorted(Path(models_dir).glob(f"{kind}-v*.json")):
        if re.fullmatch(rf"{re.escape(kind)}-v\d+\.json", p.name):
            out.append(json.loads(p.read_text()))
    return sorted(out, key=lambda m: m["version"])


def load_model(models_dir: Path, meta: dict):
    path = Path(models_dir) / meta["file"]
    if _sha(path) != meta["sha256"]:
        raise ValueError(f"{path.name} does not match its recorded hash: the model file was changed")
    return joblib.load(path)


def latest(models_dir: Path, kind: str) -> dict | None:
    models = list_models(models_dir, kind)
    return models[-1] if models else None
