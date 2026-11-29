"""One assessment run, end to end: load, compute features, check, report, log."""
from __future__ import annotations

import getpass
from datetime import date, datetime, timezone
from pathlib import Path

from . import __version__
from .audit import AuditLog
from .config import DataModel, Profile
from .data import Dataset, file_sha256
from .engine import assess
from .features import compute_features
from .policies import validate_policies
from .report import totals, write_run


class RunError(Exception):
    pass


def select_policies(policies, include_drafts: bool):
    chosen = [p for p in policies if p.status == "active" or (include_drafts and p.status == "draft")]
    if not chosen:
        drafts = sum(p.status == "draft" for p in policies)
        raise RunError(f"No signed-off (active) policies to run. {drafts} policies are drafts awaiting review; "
                       "sign them off, or use --include-drafts to run them as a test.")
    return chosen


def run_assessment(*, data_dir: Path, policies_dir: Path, profile_path: Path, schema_path: Path,
                   out_root: Path, audit_path: Path, as_of: date | None = None, include_drafts: bool = False,
                   run_id: str | None = None, actor: str | None = None) -> tuple[dict, dict[str, Path]]:
    model = DataModel.load(schema_path)
    profile = Profile.load(profile_path)
    policies, issues = validate_policies(policies_dir, model, profile)
    if issues:
        raise RunError("policy files have problems; run `amlengine validate`:\n  " + "\n  ".join(map(str, issues)))
    chosen = select_policies(policies, include_drafts)

    ds = Dataset.load(data_dir, model)
    if as_of is None:
        as_of = date.fromisoformat(ds.manifest["as_of"]) if "as_of" in ds.manifest else date.today()
    compute_features(ds, profile, as_of)
    summaries, findings = assess(chosen, ds, profile, as_of)

    now = datetime.now(timezone.utc)
    run_id = run_id or f"run-{now.strftime('%Y%m%dT%H%M%SZ')}"
    run = {
        "run_id": run_id,
        "generated_at": now.isoformat(timespec="seconds"),
        "as_of": as_of.isoformat(),
        "engine_version": __version__,
        "includes_drafts": any(p.status != "active" for p in chosen),
        "data": {"path": str(data_dir), "manifest": ds.manifest, "file_hashes": ds.file_hashes},
        "profile": {"id": profile.profile_id, "name": profile.name, "version": profile.version,
                    "sha256": file_sha256(profile_path)},
        "policies": [{"id": p.id, "title": p.title, "version": p.version, "status": p.status, "kind": p.kind,
                      "severity": p.severity, "sha256": file_sha256(p.path)} for p in sorted(chosen, key=lambda p: p.id)],
    }
    run["totals"] = totals(summaries, findings)
    paths = write_run(Path(out_root) / run_id, run, summaries, findings)

    AuditLog(audit_path).record("assessment_run", actor or getpass.getuser(), {
        "run_id": run_id, "as_of": run["as_of"], "includes_drafts": run["includes_drafts"],
        "policies": [f"{p['id']}@v{p['version']} ({p['status']}) {p['sha256'][:12]}" for p in run["policies"]],
        "profile_version": profile.version, "profile_sha256": run["profile"]["sha256"], "data_file_hashes": ds.file_hashes,
        "outputs": {p.name: file_sha256(p) for p in paths.values()}, "totals": run["totals"],
    })
    return run, paths
