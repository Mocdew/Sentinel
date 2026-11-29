"""Approving or rejecting a proposal: the only way a watcher finding goes live.

Approve needs a named officer and a note. It re-checks that the proposal still fits
what is live (a proposal drafted against an older value is refused, not forced),
applies the change as a new version, keeps the old version, and logs both values.
Reject keeps the proposal on record with the reason; the same change is then not
proposed again unless the source changes it.

  profile setting   the profile file gets a new version and a changelog entry;
                    the previous file is kept in <state>/history/profiles/
  reference list    a new list version; the previous one is kept in <state>/lists/history/
  new policy        a draft policy file in the drafts folder, which the engine does not
                    run, for the policy owner to complete
"""
from __future__ import annotations

import json
import re
import shutil
from datetime import date, datetime, timezone
from pathlib import Path

import yaml

from ..audit import AuditLog
from ..config import DataModel, Profile
from ..data import file_sha256
from ..policies import validate_policies
from .diff import _same
from .lists import ListStore
from .proposals import ProposalStore


class DecisionError(Exception):
    pass


def _flow(value) -> str:
    return yaml.safe_dump(value, default_flow_style=True, width=10_000, allow_unicode=True).replace("\n...\n", "").strip()


def _block(lines: list[str], name: str) -> tuple[int, int]:
    """(first, end) line indexes of `  <name>:` under `settings:`."""
    start = next((i for i, ln in enumerate(lines) if re.match(rf"^  {re.escape(name)}:\s*(#.*)?$", ln)), None)
    if start is None:
        raise DecisionError(f"setting '{name}' not found in the profile file")
    end = start + 1
    while end < len(lines) and (not lines[end].strip() or lines[end].startswith("   ")):
        end += 1
    return start, end


def edit_profile_text(text: str, name: str, new_value, *, version: int, entry: dict) -> str:
    """Change one setting's value in place, keeping the file's comments and layout."""
    lines = text.splitlines()
    start, end = _block(lines, name)
    vi = next((i for i in range(start + 1, end) if re.match(r"^    value:", lines[i])), None)
    if vi is None:
        raise DecisionError(f"setting '{name}' has no value line")
    # a block value (nested lines under `value:`) is replaced by a one-line value
    stop = vi + 1
    while stop < end and (lines[stop].startswith("      ") or not lines[stop].strip()) and \
            not re.match(r"^    \S", lines[stop] or "    x"):
        stop += 1
    if stop > vi + 1 and isinstance(new_value, dict):
        raise DecisionError(f"setting '{name}' holds several values; change it by hand")
    comment = re.search(r"\s+#.*$", lines[vi]) if stop == vi + 1 else None
    lines[vi:stop] = [f"    value: {_flow(new_value)}{comment.group(0) if comment else ''}"]
    start, end = _block(lines, name)
    for i in range(start + 1, end):
        if re.match(r"^    last_verified:", lines[i]):
            lines[i] = f"    last_verified: {entry['date']}"
    vline = next((i for i, ln in enumerate(lines) if re.match(r"^version:\s*\d+", ln)), None)
    if vline is not None:
        lines[vline] = f"version: {version}"
    else:  # an older profile file without a version: add one under its id
        pid = next((i for i, ln in enumerate(lines) if ln.startswith("profile_id:")), None)
        if pid is None:
            raise DecisionError("the profile file has no top-level 'profile_id:' line")
        lines.insert(pid + 1, f"version: {version}")
    if not any(ln.startswith("changelog:") for ln in lines):
        lines += ["", "changelog:"]
    item = yaml.safe_dump([entry], sort_keys=False, allow_unicode=True, width=10_000, default_flow_style=None)
    lines += ["  " + ln if ln else ln for ln in item.rstrip("\n").splitlines()]
    return "\n".join(lines) + "\n"


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _apply_setting(cfg, d: dict, by: str, note: str, profile_path: Path, policies_dir: Path, schema_path: Path) -> dict:
    t = d["target"]
    try:
        profile = Profile.load(profile_path)
    except Exception as e:
        raise DecisionError(f"the profile file does not read ({e}); fix it first, nothing was changed") from e
    if t["name"] not in profile.settings:
        raise DecisionError(f"the profile has no setting '{t['name']}'")
    current = profile.settings[t["name"]]["value"]
    if t["op"] == "add":
        if t["item"] in (current or []):
            raise DecisionError(f"{t['item']} is already in {t['name']}; nothing to apply (reject it as no longer needed)")
        new = list(current or []) + [t["item"]]
    elif t["op"] == "remove":
        if t["item"] not in (current or []):
            raise DecisionError(f"{t['item']} is not in {t['name']}; nothing to apply (reject it as no longer needed)")
        new = [x for x in current if x != t["item"]]
    else:
        if current != d["old_value"]:
            raise DecisionError(f"{t['name']} is now {current!r}, but this proposal was drafted against "
                                f"{d['old_value']!r}; run the watcher again for a fresh proposal")
        new = d["new_value"]
    old_text = Path(profile_path).read_text()
    old_version = profile.version
    entry = {"version": old_version + 1, "date": date.today().isoformat(), "by": by, "proposal": d["id"],
             "setting": t["name"], "old": current, "new": new, "source": d["source"]["url"], "note": note}
    new_text = edit_profile_text(old_text, t["name"], new, version=old_version + 1, entry=entry)
    hist = cfg.state_dir / "history" / "profiles"
    hist.mkdir(parents=True, exist_ok=True)
    kept = hist / f"{Path(profile_path).stem}-v{old_version}.yaml"
    shutil.copy(profile_path, kept)
    before_sha = file_sha256(profile_path)
    Path(profile_path).write_text(new_text)
    try:  # the edited file must load, hold exactly the new value, and keep every policy valid
        check = Profile.load(profile_path)
        if check.settings[t["name"]]["value"] != new or check.version != old_version + 1:
            raise DecisionError("the edited profile does not read back as intended")
        _, issues = validate_policies(policies_dir, DataModel.load(schema_path), check)
        if issues:
            raise DecisionError("policies would no longer validate: " + "; ".join(map(str, issues[:3])))
    except Exception as e:
        Path(profile_path).write_text(old_text)
        raise DecisionError(f"change not applied, profile restored: {e}") from e
    return {"what": "profile_setting", "setting": t["name"], "old": current, "new": new,
            "profile": str(profile_path), "profile_version": old_version + 1, "previous_version_kept": str(kept),
            "sha256_before": before_sha, "sha256_after": file_sha256(profile_path)}


def _apply_list(cfg, d: dict, by: str, note: str) -> dict:
    t = d["target"]
    store = ListStore(cfg.state_dir)
    current = store.load(t["name"])
    if t["op"] == "load":
        if current is not None:
            raise DecisionError(f"{t['name']} is already loaded; changes to it are proposed entry by entry")
        snap = cfg.state_dir / "snapshots" / d["source"]["id"] / (Path(d["source"]["snapshot_file"]).stem + ".json")
        meta = json.loads(snap.read_text()) if snap.exists() else None
        if not meta or meta["sha256"] != d["new_value"]["snapshot_sha256"]:
            raise DecisionError(f"the saved copy {d['source']['snapshot_file']} is missing or does not match its hash")
        entries = meta["parsed"]["items"]
    else:
        if current is None:
            raise DecisionError(f"{t['name']} has not been loaded yet")
        entries = dict(current)
        ref = t["item"]
        if t["op"] == "add_entry":
            if ref in entries:
                raise DecisionError(f"{ref} is already on {t['name']}")
            entries[ref] = d["new_value"]
        elif t["op"] == "remove_entry":
            if ref not in entries:
                raise DecisionError(f"{ref} is not on {t['name']}")
            del entries[ref]
        else:
            if ref not in entries or not _same(entries[ref], d["old_value"]):
                raise DecisionError(f"{ref} on {t['name']} no longer matches the proposal's old value; "
                                    "run the watcher again")
            entries[ref] = d["new_value"]
    old_version = store.meta(t["name"])["version"]
    version = store.write(t["name"], entries, {"approved_by": by, "approved_on": _now(), "proposal": d["id"],
                                               "note": note})
    return {"what": "reference_list", "list": t["name"], "op": t["op"], "item": t.get("item"),
            "entries": len(entries), "version": version, "previous_version": old_version,
            "sha256_after": file_sha256(store.path(t["name"]))}


def _apply_draft(cfg, d: dict, by: str, note: str) -> dict:
    num = d["id"].split("-")[1]
    pid = f"NEW-{num}"
    details = d["change"].get("details", {})
    policy = {
        "id": pid,
        "title": f"DRAFT from \"{details.get('publication', d['summary'])}\" (to complete)",
        "kind": "control", "fatf": list(d["source"].get("fatf") or []), "category": "to_decide",
        "severity": "medium", "owner": "Financial Crime Compliance", "status": "draft", "version": 1,
        "description": f"Drafted by the regulatory watcher from {d['source']['url']} ({details.get('date', '')}). "
                       f"Source text: {d['change']['evidence']}",
        "checks": [],
        "remediation": "To be written by the policy owner.",
        "review": {"reviewed_by": None, "reviewed_on": None, "notes": None},
        "changelog": [{"version": 1, "date": date.today().isoformat(), "by": by, "proposal": d["id"], "note": note}],
    }
    cfg.drafts_dir.mkdir(parents=True, exist_ok=True)
    path = cfg.drafts_dir / f"{pid}.yaml"
    if path.exists():
        raise DecisionError(f"{path} already exists")
    header = ("# Draft policy from the regulatory watcher. NOT RUN by the engine while it is in the drafts folder.\n"
              "# To complete: set the category, FATF references and severity, write its checks, have it\n"
              "# reviewed, then move it into the right policies/ folder.\n")
    path.write_text(header + yaml.safe_dump(policy, sort_keys=False, allow_unicode=True, width=100))
    return {"what": "new_policy_draft", "policy_id": pid, "path": str(path), "sha256_after": file_sha256(path)}


def decide(cfg, prop, *, approve: bool, by: str | None, note: str | None, profile_path: Path,
           policies_dir: Path, schema_path: Path, audit_path: Path):
    d = prop.data
    if d["status"] != "pending":
        raise DecisionError(f"{d['id']} is {d['status']}, not pending")
    if not by or not by.strip() or by.strip().lower() == "watcher":
        raise DecisionError("name the compliance officer deciding, with --by")
    if not note or not note.strip():
        raise DecisionError("give the reason for the decision, with --note")
    by, note = by.strip(), note.strip()
    log = AuditLog(audit_path)
    store = ProposalStore(cfg.state_dir)
    if not approve:
        d["status"] = "rejected"
        d["decision"] = {"by": by, "on": _now(), "note": note}
        store.save(prop)
        log.record("watcher_decision", by, {"proposal": d["id"], "decision": "rejected", "note": note,
                                            "summary": d["summary"]})
        return prop, f"{d['id']} rejected and kept on record. Nothing changed."
    t = d["target"]["type"]
    if t == "profile_setting":
        applied = _apply_setting(cfg, d, by, note, profile_path, policies_dir, schema_path)
        message = (f"{d['id']} approved. {applied['setting']}: {applied['old']} -> {applied['new']}. "
                   f"Profile is now version {applied['profile_version']}; the next assessment run uses it.")
    elif t == "reference_list":
        applied = _apply_list(cfg, d, by, note)
        message = f"{d['id']} approved. {applied['list']} is now version {applied['version']} ({applied['entries']} entries)."
    else:
        applied = _apply_draft(cfg, d, by, note)
        message = (f"{d['id']} approved. Draft policy {applied['policy_id']} written to {applied['path']}; "
                   "it is not run until it is completed, reviewed and moved into policies/.")
    d["status"] = "approved"
    d["decision"] = {"by": by, "on": _now(), "note": note}
    d["applied"] = applied
    store.save(prop)
    log.record("watcher_decision", by, {"proposal": d["id"], "decision": "approved", "note": note,
                                        "summary": d["summary"], "applied": applied})
    return prop, message
