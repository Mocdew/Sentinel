"""Sentinel on a host that keeps no files between requests (Vercel), with no database to set up.

`amlengine api bundle` puts everything the screens read into one folder (default build/vercel): the code,
config, policies, profile, schema, the synthetic data, the model results in reports/, the model versions and
their cards, the built screens, and the invented Gate 4 watcher pages. Deploy that folder from your Mac:

    cd build/vercel && npx vercel deploy --prod

When the app starts on the host, it copies those files into temporary storage (/tmp/sentinel) and rebuilds the
screens' working copy from the model results there, the same way `amlengine api serve --demo` does on a Mac.
It is a demo: what people do (decisions, notes, sign-ins, audit entries) lasts only until the host restarts the
app, and a restart may sign people out. Retraining runs only locally. Nothing on the host touches your real
database, audit log, users, data or models: they are not in the bundle.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from ..config import ROOT
from ..dashboard.settings import Settings

WORK = Path(os.environ.get("SENTINEL_WORK_DIR", "/tmp/sentinel"))
MARKER = ".sentinel-bundle"

# What the hosted app reads, relative to the project folder. Analyst feedback in data/feedback is left out:
# the hosted copy starts without anyone's decisions.
COPY = ["amlengine", "config", "policies", "profiles", "schema", "data", "docs/models", "tests/fixtures/watcher"]
SKIP = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store", "feedback")
# Third-party packages the hosted app needs, pinned to the versions installed here.
PACKAGES = ["fastapi", "starlette", "pydantic", "sqlalchemy", "pyyaml", "numpy", "pandas", "beautifulsoup4", "joblib", "networkx", "rapidfuzz"]
VERCEL_JSON = '{\n  "regions": ["fra1"]\n}\n'


# ------------------------------------------------------------------ on the host
def hosted_settings(root: Path = ROOT, work: Path = WORK) -> Settings:
    """Settings for the bundle in `root`, with everything the app writes in `work`. Makes the copies on first use."""
    from ..config import Phase3Config
    from .demo import prepare_demo
    root, work = Path(root).resolve(), Path(work).resolve()
    s = Settings.load(root / "config" / "dashboard.yaml", root=root)
    phase3 = root / "config" / "phase3.yaml"
    cfg = Phase3Config.load(phase3)
    s.database_url = f"sqlite:///{root / 'dashboard' / 'sentinel.db'}"   # not in the bundle: the copy starts empty
    s.audit_path = root / "audit" / "audit_log.jsonl"                      # not in the bundle: a new chain
    s.policies_dir, s.profile_path = root / "policies", root / "profiles" / "fatf_baseline.yaml"
    s.schema_path, s.watcher_path, s.phase3_path = root / "schema" / "data_model.yaml", root / "config" / "watcher.yaml", phase3
    s.extra = {**s.extra, "models_dir": root / cfg.get("models_dir"), "cards_dir": root / cfg.get("governance.cards_dir")}
    first = not (work / "DEMO_READY").exists()
    d = prepare_demo(s, work)
    d.users_file = work / "users.yaml"
    d.extra = {**d.extra, "hosted": True}
    if first:
        from ..audit import AuditLog
        AuditLog(d.audit_path).record("hosted_copy_started", "sentinel", {
            "note": "Temporary copy on the host. It is lost when the host restarts the app."})
    return d


def create_hosted_app(root: Path = ROOT, work: Path = WORK):
    """The FastAPI app for the host: working copy in `work`, model results loaded, demo sign-ins set up."""
    from ..dashboard import connectors, db
    from .app import create_app
    s = hosted_settings(root, work)
    con = connectors.make(s.evidence_connector, s.data_dir, s.schema_path)
    con = con if getattr(con, "available", lambda: True)() else None
    db.load_runs(db.connect(s.database_url), s.reports_dir, con)   # runs already loaded are skipped
    if s.extra.get("demo_accounts"):
        try:
            from ..dashboard.access import seed_demo_accounts
        except ImportError:
            pass
        else:
            seed_demo_accounts(s)
    return create_app(s, Path(root).resolve() / "web" / "dist")


# ------------------------------------------------------------------ on your Mac
def _requirements() -> str:
    from importlib.metadata import PackageNotFoundError, version
    lines = []
    for p in PACKAGES:
        try:
            lines.append(f"{p}=={version(p)}")
        except PackageNotFoundError:
            lines.append(p)
    return "\n".join(lines) + "\n"


def make_bundle(out: Path, *, root: Path = ROOT, build_web: bool = True) -> Path:
    """Assemble the folder to deploy. A Vercel project link (.vercel) already in `out` is kept."""
    out, root = Path(out).resolve(), Path(root).resolve()
    if out == root or out in root.parents or (root in out.parents and root / "build" not in (out, *out.parents)):
        raise ValueError(f"choose a folder under {root / 'build'} or outside the project, not {out}")
    if out.exists() and any(out.iterdir()) and not (out / MARKER).exists():
        raise ValueError(f"{out} has files that were not made by this command: choose an empty folder")
    web = root / "web"
    if build_web:
        npm = shutil.which("npm")
        if npm is None:
            raise ValueError("npm is needed to build the screens (or pass --skip-build to use web/dist as it is)")
        subprocess.run([npm, "run", "build"], cwd=web, check=True)
    if not (web / "dist" / "index.html").exists():
        raise ValueError(f"no built screens in {web / 'dist'}: run `npm run build` in web/")
    runs = sorted(d for d in (root / "reports").glob("run-*") if (d / "results.json").exists())
    if not runs:
        raise ValueError(f"no model results in {root / 'reports'}: run an assessment first")
    from ..config import Phase3Config
    models = root / Phase3Config.load(root / "config" / "phase3.yaml").get("models_dir")

    link = out / ".vercel"
    kept = None
    if link.exists():
        kept = out.parent / ".vercel-link-kept"
        shutil.rmtree(kept, ignore_errors=True)
        shutil.move(str(link), kept)
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    if kept is not None:
        shutil.move(str(kept), link)

    for rel in COPY:
        if (root / rel).exists():
            shutil.copytree(root / rel, out / rel, ignore=SKIP)
    for d in runs:
        shutil.copytree(d, out / "reports" / d.name, ignore=SKIP)
    if models.exists():
        shutil.copytree(models, out / models.relative_to(root), ignore=SKIP)
    shutil.copytree(web / "dist", out / "web" / "dist")

    (out / "index.py").write_text('"""Vercel entry point. Made by `amlengine api bundle`; see amlengine/api/hosted.py."""\n'
                                  "from amlengine.api.hosted import create_hosted_app\n\napp = create_hosted_app()\n")
    (out / "requirements.txt").write_text(_requirements())
    (out / ".python-version").write_text("3.12\n")
    (out / "vercel.json").write_text(VERCEL_JSON)
    (out / MARKER).write_text("Made by `amlengine api bundle`. Rebuilt from scratch each time; do not edit.\n")
    return out
