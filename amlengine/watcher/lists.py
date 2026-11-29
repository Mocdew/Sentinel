"""Reference sanctions lists the watcher maintains (for example UN-CONSOLIDATED).

  <state>/lists/<LIST>.csv                 the live list, in our sanctions_entries columns
  <state>/lists/<LIST>.meta.json           version, when, who approved, from which proposal
  <state>/lists/history/<LIST>-v<N>.csv    every earlier version

Real list entries name real people, so they live in the git-ignored state folder,
never in the repository (where every name is invented).
"""
from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

COLUMNS = ["entry_id", "list_name", "full_name", "aliases", "entity_type", "country", "date_of_birth", "listed_date"]


class ListStore:
    def __init__(self, state_dir: Path):
        self.root = Path(state_dir) / "lists"

    def path(self, name: str) -> Path:
        return self.root / f"{name}.csv"

    def meta(self, name: str) -> dict:
        p = self.root / f"{name}.meta.json"
        return json.loads(p.read_text()) if p.exists() else {"version": 0}

    def load(self, name: str) -> dict[str, dict] | None:
        p = self.path(name)
        if not p.exists():
            return None
        with p.open(newline="") as fh:
            rows = list(csv.DictReader(fh))
        for r in rows:
            r["aliases"] = [a for a in r["aliases"].split(";") if a]
        return {r["entry_id"]: r for r in rows}

    def write(self, name: str, entries: dict[str, dict], meta: dict) -> int:
        self.root.mkdir(parents=True, exist_ok=True)
        old = self.meta(name)
        if self.path(name).exists():
            (self.root / "history").mkdir(exist_ok=True)
            shutil.copy(self.path(name), self.root / "history" / f"{name}-v{old['version']}.csv")
        version = old["version"] + 1
        with self.path(name).open("w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(COLUMNS)
            for ref in sorted(entries):
                e = entries[ref]
                w.writerow([";".join(e.get(c) or []) if c == "aliases" else (e.get(c) or "") for c in COLUMNS])
        (self.root / f"{name}.meta.json").write_text(json.dumps({**meta, "version": version, "entries": len(entries)},
                                                                indent=2, sort_keys=True))
        return version
