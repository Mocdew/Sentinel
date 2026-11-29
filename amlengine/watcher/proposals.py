"""Proposals: one per change, waiting for a compliance officer.

Each proposal shows the old value, the new value, the source text it rests on and
the hash of the saved copy it came from, and names the policies it affects.

  pending     waiting for a decision
  approved    applied: a new profile, list or draft version exists
  rejected    kept on record with the officer's reason
  superseded  a newer reading of the same thing replaced it before anyone decided
  withdrawn   the source no longer shows the change (e.g. a country was listed, then delisted)
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import yaml

from .diff import Change

OPEN = "pending"
STATUSES = {"pending", "approved", "rejected", "superseded", "withdrawn"}


def affected_policies(policies_dir: Path, setting: str | None, listed: list[str]) -> list[str]:
    """Policies named for the source, plus any policy that reads the setting."""
    found = set(listed or [])
    if setting:
        rx = re.compile(r"\$profile\." + re.escape(setting) + r"\b")
        for f in sorted(Path(policies_dir).rglob("*.yaml")):
            if "drafts" in f.parts:
                continue
            text = f.read_text()
            if rx.search(text):
                m = re.search(r"^id:\s*(\S+)", text, re.M)
                if m:
                    found.add(m.group(1))
    return sorted(found)


def target_of(source, ch: Change) -> dict:
    """What approving the proposal would change."""
    if ch.kind in ("country_added", "country_removed"):
        return {"type": "profile_setting", "name": source.feeds["setting"],
                "op": "add" if ch.kind == "country_added" else "remove", "item": ch.key}
    if ch.kind == "obligation":
        return {"type": "profile_setting", "name": ch.key, "op": "set", "item": None}
    if ch.kind == "list_loaded":
        return {"type": "reference_list", "name": source.feeds["list"], "op": "load", "item": None}
    if ch.kind in ("entry_added", "entry_removed", "entry_amended"):
        return {"type": "reference_list", "name": source.feeds["list"],
                "op": {"entry_added": "add_entry", "entry_removed": "remove_entry", "entry_amended": "amend_entry"}[ch.kind],
                "item": ch.key}
    if ch.kind == "publication_unmatched":
        return {"type": "new_policy", "name": None, "op": "draft", "item": ch.key}
    raise ValueError(f"no target for change kind {ch.kind}")


def slot_of(target: dict) -> str:
    """Proposals about the same thing share a slot; a newer one supersedes an older pending one."""
    t = target
    if t["type"] == "profile_setting" and t["op"] in ("add", "remove"):
        return f"setting:{t['name']}:{t['item']}"
    if t["type"] == "profile_setting":
        return f"setting:{t['name']}"
    if t["type"] == "reference_list" and t["op"] == "load":
        return f"list:{t['name']}:load"
    if t["type"] == "reference_list":
        return f"list:{t['name']}:{t['item']}"
    return f"new_policy:{t['item']}"


def fingerprint(target: dict, new_value) -> str:
    body = json.dumps({"target": target, "new": new_value}, sort_keys=True, default=str)
    return hashlib.sha256(body.encode()).hexdigest()[:16]


@dataclass
class Proposal:
    data: dict

    @property
    def id(self) -> str:
        return self.data["id"]

    @property
    def status(self) -> str:
        return self.data["status"]


class ProposalStore:
    def __init__(self, state_dir: Path):
        self.root = Path(state_dir) / "proposals"

    def all(self) -> list[Proposal]:
        if not self.root.exists():
            return []
        return [Proposal(yaml.safe_load(p.read_text())) for p in sorted(self.root.glob("WP-*.yaml"))]

    def get(self, pid: str) -> Proposal:
        p = self.root / f"{pid}.yaml"
        if not p.exists():
            raise KeyError(f"no proposal {pid}")
        return Proposal(yaml.safe_load(p.read_text()))

    def save(self, prop: Proposal) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / f"{prop.id}.yaml"
        path.write_text(yaml.safe_dump(prop.data, sort_keys=False, allow_unicode=True, width=100))
        return path

    def _next_id(self) -> str:
        nums = [int(p.stem.split("-")[1]) for p in self.root.glob("WP-*.yaml")] if self.root.exists() else []
        return f"WP-{max(nums, default=0) + 1:04d}"

    def propose(self, source, ch: Change, snapshot: dict, policies_dir: Path) -> tuple[str, Proposal]:
        """('new' | 'duplicate' | 'previously_rejected', proposal)."""
        target = target_of(source, ch)
        new_value = ch.after if target["type"] != "new_policy" else ch.extra.get("obligations")
        if target["op"] == "load":  # the entries themselves stay in the saved copy this hash names
            new_value = {"entries": ch.after, "snapshot_sha256": snapshot["sha256"]}
        # Adding or removing one country is the same proposal whatever else the list holds by then.
        fp = fingerprint(target, None if target["op"] in ("add", "remove") else new_value)
        slot = slot_of(target)
        existing = self.all()
        for p in existing:
            if p.data["fingerprint"] == fp and p.status == OPEN:
                return "duplicate", p
            if p.data["fingerprint"] == fp and p.status == "rejected":
                return "previously_rejected", p
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        setting = target["name"] if target["type"] == "profile_setting" else None
        prop = Proposal({
            "id": self._next_id(), "status": OPEN, "created_at": now,
            "summary": ch.summary,
            "source": {"id": source.id, "title": source.title, "url": ch.link or source.url,
                       "fetched_at": snapshot["fetched_at"], "snapshot_sha256": snapshot["sha256"],
                       "snapshot_file": snapshot["raw_file"], "fatf": source.fatf},
            "change": {"kind": ch.kind, "key": ch.key, "evidence": ch.evidence, **({"details": ch.extra} if ch.extra else {})},
            "target": target,
            "old_value": ch.before, "new_value": new_value,
            "affected_policies": affected_policies(policies_dir, setting, source.policies) if target["type"] != "new_policy" else [],
            "fingerprint": fp, "slot": slot,
            "decision": {"by": None, "on": None, "note": None},
        })
        for p in existing:
            if p.data["slot"] == slot and p.status == OPEN:
                p.data["status"] = "superseded"
                p.data["decision"] = {"by": "watcher", "on": now, "note": f"replaced by {prop.id}"}
                self.save(p)
        self.save(prop)
        return "new", prop

    def withdraw_missing(self, source_id: str, live_slots: set[str]) -> list[Proposal]:
        """Pending proposals from a list source whose change the source no longer shows."""
        out = []
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        for p in self.all():
            if p.status == OPEN and p.data["source"]["id"] == source_id and p.data["slot"] not in live_slots:
                p.data["status"] = "withdrawn"
                p.data["decision"] = {"by": "watcher", "on": now, "note": "the source no longer shows this change"}
                self.save(p)
                out.append(p)
        return out
