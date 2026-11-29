"""What the compliance officer sees: the proposal queue and each proposal in full."""
from __future__ import annotations

import json

from .proposals import ProposalStore
from .run import STATUS_TEXT


def _short(v, limit=90) -> str:
    text = json.dumps(v, ensure_ascii=False, default=str) if not isinstance(v, str) else v
    return text if len(text) <= limit else text[:limit - 3] + "..."


def render_run_short(run: dict, state_dir) -> str:
    lines = [f"Watcher check {run['run_id']} ({run['mode']})"]
    for s in run["sources"]:
        extra = ""
        if s["proposals"]:
            extra = f": {len(s['proposals'])} new proposal(s)"
        if s.get("error"):
            extra = f": {s['error']}"
        lines.append(f"  {s['source']:28} {STATUS_TEXT.get(s['status'], s['status'])}{extra}")
        for p in s["proposals"]:
            lines.append(f"      {p['id']}  {p['summary']}")
    lines.append(f"\n{len(run['alerts'])} alert(s). {len(run['pending'])} proposal(s) waiting for a decision.")
    lines.append(f"Report: {state_dir / 'runs' / (run['run_id'] + '.md')}")
    if run["pending"]:
        lines.append("Review with `amlengine watch show <ID>`; nothing is live until it is approved.")
    return "\n".join(lines)


def render_list(props, show_all: bool) -> str:
    rows = [p for p in props if show_all or p.status == "pending"]
    if not rows:
        return "No proposals waiting for a decision." if not show_all else "No proposals yet."
    lines = [f"  {'ID':8} {'STATUS':10} SUMMARY"]
    for p in rows:
        lines.append(f"  {p.id:8} {p.status:10} {p.data['summary']}")
    return "\n".join(lines)


def render_show(p) -> str:
    d = p.data
    t = d["target"]
    where = {"profile_setting": f"profile setting `{t['name']}` ({t['op']}{' ' + t['item'] if t.get('item') else ''})",
             "reference_list": f"reference list `{t['name']}` ({t['op']}{' ' + t['item'] if t.get('item') else ''})",
             "new_policy": "a new draft policy for the officer to complete"}[t["type"]]
    lines = [f"{d['id']}  [{d['status']}]  {d['summary']}", "",
             f"Would change:  {where}",
             f"Old value:     {_short(d['old_value'])}",
             f"New value:     {_short(d['new_value'])}",
             f"Policies:      {', '.join(d['affected_policies']) or 'none yet'}",
             "",
             f"Source:        {d['source']['title']}",
             f"Link:          {d['source']['url']}",
             f"Fetched:       {d['source']['fetched_at']}  (copy {d['source']['snapshot_sha256'][:16]}..., "
             f"{d['source']['snapshot_file']})",
             "Source text:", f"  {d['change']['evidence']}"]
    if d["status"] != "pending":
        dec = d["decision"]
        lines += ["", f"Decision:      {d['status']} by {dec['by']} on {dec['on']}", f"Note:          {dec['note']}"]
        if d.get("applied"):
            lines.append(f"Applied:       {_short(d['applied'], 200)}")
    return "\n".join(lines)


def command(args, cfg) -> int:
    store = ProposalStore(cfg.state_dir)
    if args.action == "list":
        print(render_list(store.all(), args.all))
        return 0
    if not args.proposal:
        print(f"`watch {args.action}` needs a proposal ID, e.g. WP-0001")
        return 2
    try:
        prop = store.get(args.proposal)
    except KeyError as e:
        print(e.args[0])
        return 2
    if args.action == "show":
        print(render_show(prop))
        return 0
    from .apply import DecisionError, decide
    try:
        prop, message = decide(cfg, prop, approve=args.action == "approve", by=args.by, note=args.note,
                               profile_path=args.profile, policies_dir=args.policies, schema_path=args.schema,
                               audit_path=args.audit)
    except DecisionError as e:
        print(f"Not done: {e}")
        return 1
    print(message)
    return 0
