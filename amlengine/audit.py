"""Tamper-evident audit log: one JSON line per event, each holding the hash of the line before.

Editing, deleting or reordering any past entry breaks the chain, and `verify`
reports the first line where it breaks.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

GENESIS = "0" * 64


def _digest(entry: dict) -> str:
    body = {k: v for k, v in entry.items() if k != "hash"}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class AuditLog:
    def __init__(self, path: Path):
        self.path = Path(path)

    def _last_hash(self) -> str:
        last = GENESIS
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                if line.strip():
                    last = json.loads(line)["hash"]
        return last

    def record(self, event: str, actor: str, details: dict) -> dict:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        entry = {"ts": datetime.now(timezone.utc).isoformat(timespec="seconds"), "event": event,
                 "actor": actor, "details": details, "prev_hash": self._last_hash()}
        entry["hash"] = _digest(entry)
        with self.path.open("a") as fh:
            fh.write(json.dumps(entry, sort_keys=True) + "\n")
        return entry

    def verify(self) -> tuple[bool, int, str]:
        """Returns (intact, entries checked, explanation)."""
        if not self.path.exists():
            return True, 0, "no audit log yet"
        prev, n = GENESIS, 0
        for i, line in enumerate(self.path.read_text().splitlines(), 1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:
                return False, n, f"line {i} is not valid JSON"
            if entry.get("prev_hash") != prev:
                return False, n, f"line {i} does not follow the line before it (an entry was removed or reordered)"
            if _digest(entry) != entry.get("hash"):
                return False, n, f"line {i} was changed after it was written"
            prev, n = entry["hash"], n + 1
        return True, n, f"all {n} entries intact"
