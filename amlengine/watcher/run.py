"""One watcher check over every source: fetch, compare, propose, report, log.

For each source:
  1. fetch the current copy (a failure is an alert)
  2. same hash as the last good copy: log "unchanged" and stop
  3. read it (a reader failure is an alert; the copy is kept aside, not used as a baseline)
  4. compare with what the system holds now and draft a proposal per change
Nothing here changes the profile, a policy or a list.
"""
from __future__ import annotations

import getpass
import json
from datetime import datetime, timezone
from pathlib import Path

from ..audit import AuditLog
from ..config import Profile
from . import diff, parse
from .fetch import FetchError
from .lists import ListStore
from .proposals import ProposalStore, slot_of, target_of
from .sources import WatcherConfig
from .store import SnapshotStore


def check_source(source, fetcher, cfg: WatcherConfig, profile: Profile, policies_dir: Path,
                 snapshots: SnapshotStore, proposals: ProposalStore, lists: ListStore) -> dict:
    res = {"source": source.id, "title": source.title, "status": None, "proposals": [], "notes": [],
           "skipped": [], "withdrawn": [], "error": None}
    try:
        got = fetcher.get(source)
    except FetchError as e:
        res.update(status="fetch_failed", error=str(e))
        return res
    res.update(origin=got.origin, sha256=got.sha256)
    previous = snapshots.latest(source.id)
    if previous and previous["sha256"] == got.sha256:
        res["status"] = "unchanged"
        return res
    try:
        parsed = parse.read(source, got.content)
    except parse.ExtractionError as e:
        snapshots.save(got, source.format, {}, failed=True, error=str(e))
        res.update(status="extraction_failed", error=str(e))
        return res
    snap_path = snapshots.save(got, source.format, parsed)
    snapshot = json.loads(snap_path.read_text())

    if source.parser == "country_list":
        setting = source.feeds["setting"]
        changes = diff.country_changes(source, parsed, profile.settings[setting]["value"])
    elif source.parser == "un_xml":
        changes = diff.entry_changes(source, parsed, lists.load(source.feeds["list"]))
    else:
        changes, notes = diff.publication_changes(source, parsed, previous and previous["parsed"],
                                                  cfg.obligations, profile)
        res["notes"] = notes

    for ch in changes:
        outcome, prop = proposals.propose(source, ch, snapshot, policies_dir)
        if outcome == "new":
            res["proposals"].append({"id": prop.id, "summary": prop.data["summary"]})
        else:
            res["skipped"].append({"id": prop.id, "why": outcome.replace("_", " "), "summary": ch.summary})
    if source.parser != "publications":  # list sources show their full state each time
        live = {slot_of(target_of(source, ch)) for ch in changes}
        res["withdrawn"] = [p.id for p in proposals.withdraw_missing(source.id, live)]
    res["status"] = "changed" if changes else "no_difference"
    return res


def run_watch(cfg: WatcherConfig, fetcher, *, profile_path: Path, policies_dir: Path, audit_path: Path,
              mode: str, only: list[str] | None = None, actor: str | None = None) -> dict:
    actor = actor or getpass.getuser()
    profile = Profile.load(profile_path)
    snapshots, proposals, lists = SnapshotStore(cfg.state_dir), ProposalStore(cfg.state_dir), ListStore(cfg.state_dir)
    log = AuditLog(audit_path)
    now = datetime.now(timezone.utc)
    run = {"run_id": f"watch-{now.strftime('%Y%m%dT%H%M%SZ')}", "started_at": now.isoformat(timespec="seconds"),
           "mode": mode, "profile": str(profile_path), "sources": []}
    for source in cfg.sources:
        if only and source.id not in only:
            continue
        res = check_source(source, fetcher, cfg, profile, policies_dir, snapshots, proposals, lists)
        run["sources"].append(res)
        log.record("watcher_check", actor, {"run_id": run["run_id"], "source": source.id, "status": res["status"],
                                            "sha256": res.get("sha256"), "origin": res.get("origin"),
                                            "proposals": [p["id"] for p in res["proposals"]],
                                            "withdrawn": res["withdrawn"]})
        if res["error"]:
            log.record("watcher_alert", actor, {"run_id": run["run_id"], "source": source.id,
                                                "status": res["status"], "error": res["error"]})
        for p in res["proposals"]:
            prop = proposals.get(p["id"])
            log.record("watcher_proposal", actor, {"run_id": run["run_id"], "proposal": prop.id,
                                                   "summary": prop.data["summary"], "target": prop.data["target"],
                                                   "snapshot_sha256": prop.data["source"]["snapshot_sha256"]})
    run["alerts"] = [s for s in run["sources"] if s["error"]]
    run["pending"] = [p.id for p in proposals.all() if p.status == "pending"]
    out = cfg.state_dir / "runs"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{run['run_id']}.json").write_text(json.dumps(run, indent=2, ensure_ascii=False))
    (out / f"{run['run_id']}.md").write_text(render_run(run))
    return run


STATUS_TEXT = {"unchanged": "unchanged since the last check", "no_difference": "new copy, nothing to propose",
               "changed": "changed", "fetch_failed": "ALERT: could not fetch",
               "extraction_failed": "ALERT: could not read (layout changed?)"}


def render_run(run: dict) -> str:
    lines = [f"# Watcher check {run['run_id']}", "", f"Mode: {run['mode']}. Started {run['started_at']}.",
             "Nothing below is live until a compliance officer approves it (`amlengine watch approve`).", ""]
    for s in run["sources"]:
        lines.append(f"## {s['title']}")
        lines.append(f"- Status: {STATUS_TEXT.get(s['status'], s['status'])}")
        if s.get("error"):
            lines.append(f"- Problem: {s['error']}")
        for p in s["proposals"]:
            lines.append(f"- New proposal {p['id']}: {p['summary']}")
        for p in s["skipped"]:
            lines.append(f"- Not proposed again ({p['why']}, {p['id']}): {p['summary']}")
        for pid in s["withdrawn"]:
            lines.append(f"- Withdrawn {pid}: the source no longer shows this change")
        for n in s.get("notes", []):
            lines.append(f"- Read \"{n['title']}\": {n['result']}")
        lines.append("")
    lines.append(f"Alerts: {len(run['alerts'])}. Proposals waiting for a decision: {len(run['pending'])}"
                 + (f" ({', '.join(run['pending'])})" if run["pending"] else "") + ".")
    return "\n".join(lines) + "\n"
