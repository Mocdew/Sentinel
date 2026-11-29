"""Saved copies of each source: the raw bytes, their hash, and what was read from them.

  <state>/snapshots/<source>/<n>-<when>-<sha12>.<format> raw copy
  <state>/snapshots/<source>/<n>-<when>-<sha12>.json     metadata and parsed items
  <state>/snapshots/<source>/failed/...                copies the reader could not read

Only copies that were read successfully become the baseline for the next comparison,
so one broken page never makes the next good one look like a mass change.
"""
from __future__ import annotations

import json
from pathlib import Path

from .fetch import Fetched


class SnapshotStore:
    def __init__(self, state_dir: Path):
        self.root = Path(state_dir) / "snapshots"

    def _stem(self, f: Fetched) -> str:
        when = f.fetched_at.replace("-", "").replace(":", "").replace("+0000", "Z").replace("+00:00", "Z")
        return f"{when}-{f.sha256[:12]}"

    def save(self, f: Fetched, fmt: str, parsed: dict, *, failed: bool = False, error: str | None = None) -> Path:
        folder = self.root / f.source_id / ("failed" if failed else "")
        folder.mkdir(parents=True, exist_ok=True)
        # A running number first, so copies sort in the order they were taken even within one second.
        stem = f"{len(list(folder.glob('*.json'))) + 1:06d}-{self._stem(f)}"
        (folder / f"{stem}.{fmt}").write_bytes(f.content)
        meta = {"source_id": f.source_id, "origin": f.origin, "sha256": f.sha256, "fetched_at": f.fetched_at,
                "raw_file": f"{stem}.{fmt}", "failed": failed, "error": error, "parsed": parsed}
        path = folder / f"{stem}.json"
        path.write_text(json.dumps(meta, indent=2, sort_keys=True, ensure_ascii=False))
        return path

    def latest(self, source_id: str) -> dict | None:
        folder = self.root / source_id
        if not folder.exists():
            return None
        files = sorted(folder.glob("*.json"))
        return json.loads(files[-1].read_text()) if files else None
