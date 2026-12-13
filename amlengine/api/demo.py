"""Demo mode (`amlengine api serve --demo [DIR]`): the screens on a separate copy of everything they write to.

The first start copies the dashboard database, the audit log, the data folder, the FATF profile, the
policies, the model versions and their cards into DIR, and seeds the watcher's state from the invented Gate 4 test pages
(tests/fixtures/watcher, stages v1 then v2). Every proposal made that way is marked `fixture: true`, and
the screens say so. Later starts reuse DIR, so what people did in the demo is kept until DIR is deleted.

Sign-ins still come from the real users file: the same people, on a copy. Nothing done in demo mode
touches the real database, audit log, data, profile, policies, watcher state, models or model cards.
"""
from __future__ import annotations

import dataclasses
import shutil
from pathlib import Path

from ..config import ROOT
from ..dashboard.settings import Settings

FIXTURES = ROOT / "tests" / "fixtures" / "watcher"
READY = "DEMO_READY"


def demo_settings(s: Settings, folder: Path) -> Settings:
    """The same settings, pointed at the copies in `folder`."""
    folder = Path(folder).resolve()
    return dataclasses.replace(
        s, database_url=f"sqlite:///{folder / 'sentinel.db'}", audit_path=folder / "audit_log.jsonl",
        data_dir=folder / "data", profile_path=folder / "profile.yaml", policies_dir=folder / "policies",
        watch_state=folder / "watch", export_dir=folder / "exports",
        extra={**s.extra, "drafts_dir": folder / "drafts", "models_dir": folder / "models", "cards_dir": folder / "cards",
               "demo": True, "demo_dir": str(folder)})


def prepare_demo(s: Settings, folder: Path) -> Settings:
    """Make the copies on first use, then return settings that point at them."""
    folder = Path(folder).resolve()
    d = demo_settings(s, folder)
    if (folder / READY).exists():
        _copy_models(s, d)          # demo folders made before model copies existed get them now
        return d
    if not s.database_url.startswith("sqlite:///"):
        raise ValueError("demo mode copies the SQLite database; it does not copy a PostgreSQL one")
    if folder.exists() and any(folder.iterdir()):
        raise ValueError(f"{folder} has files but no {READY} marker: delete it or choose an empty folder")
    folder.mkdir(parents=True, exist_ok=True)
    real_db = Path(s.database_url[len("sqlite:///"):])
    if real_db.exists():
        shutil.copy2(real_db, folder / "sentinel.db")
    if s.audit_path.exists():
        shutil.copy2(s.audit_path, d.audit_path)          # the copy's chain carries on from the real one
    if s.data_dir.exists():
        shutil.copytree(s.data_dir, d.data_dir)
    shutil.copy2(s.profile_path, d.profile_path)
    shutil.copytree(s.policies_dir, d.policies_dir, ignore=shutil.ignore_patterns("drafts"))
    _copy_models(s, d)
    _seed_proposals(d)
    (folder / READY).write_text("Demo copy made by `amlengine api serve --demo`. Delete this folder to start over.\n")
    return d


def _copy_models(s: Settings, d: Settings) -> None:
    """Model versions and cards, so building a candidate in the demo writes only to the copy."""
    from ..dashboard.services import _ml_dirs
    models_dir, cards_dir = _ml_dirs(s)
    for src, dst in ((Path(models_dir), d.extra["models_dir"]), (Path(cards_dir), d.extra["cards_dir"])):
        if not dst.exists():
            if src.exists():
                shutil.copytree(src, dst)
            else:
                dst.mkdir(parents=True)


def _seed_proposals(d: Settings) -> None:
    from ..watcher.fetch import OfflineFetcher
    from ..watcher.proposals import ProposalStore
    from ..watcher.run import run_watch
    from ..watcher.sources import WatcherConfig
    cfg = WatcherConfig.load(d.watcher_path, state_dir=d.watch_state, drafts_dir=d.extra["drafts_dir"])
    for stage in ("v1", "v2"):
        run_watch(cfg, OfflineFetcher(FIXTURES / stage), profile_path=d.profile_path, policies_dir=d.policies_dir,
                  audit_path=d.audit_path, mode=f"demo fixtures {stage}", actor="watcher")
    store = ProposalStore(cfg.state_dir)
    for p in store.all():
        p.data["fixture"] = True
        store.save(p)
