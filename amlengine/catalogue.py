"""Readable review pack: every policy rendered in plain English for sign-off."""
from __future__ import annotations

from datetime import date
from typing import Any

from .config import PROFILE_PREFIX, DataModel, Profile
from .policies import SEVERITIES, Issue, Policy

OP_WORDS = {
    "eq": "is", "ne": "is not", "gt": "is greater than", "gte": "is at least",
    "lt": "is less than", "lte": "is at most", "in": "is one of", "not_in": "is not one of",
    "exists": "is recorded", "missing": "is empty",
    "before": "is before", "after": "is after", "on_or_before": "is on or before", "on_or_after": "is on or after",
    "within_days": "is within the last", "within_months": "is within the last", "older_than_days": "is more than",
}


def _fmt(v: Any) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return f"{v:,}"
    if isinstance(v, list):
        return ", ".join(_fmt(x) for x in v) if v else "(empty list)"
    return str(v)


def _value_words(cond: dict, profile: Profile) -> str:
    op, value = cond["op"], cond.get("value")
    if isinstance(value, dict):
        return f"`{value['field']}`"
    shown = value
    note = ""
    if isinstance(value, str) and value.startswith(PROFILE_PREFIX):
        try:
            shown = profile.lookup(value)
        except KeyError:
            shown = "?"
        note = f" *(profile: {value[len(PROFILE_PREFIX):]})*"
    words = _fmt(shown)
    if op in ("within_days", "older_than_days"):
        words += " days" + ("" if op == "within_days" else " ago")
    elif op == "within_months":
        words += " months"
    return words + note


def render_condition(cond: dict, profile: Profile, depth: int = 0) -> list[str]:
    pad = "    " * depth
    for combo, words in (("all", "all of these hold:"), ("any", "at least one of these holds:")):
        if combo in cond:
            lines = [f"{pad}- {words}"]
            for sub in cond[combo]:
                lines += render_condition(sub, profile, depth + 1)
            return lines
    if "not" in cond:
        return [f"{pad}- this does **not** hold:"] + render_condition(cond["not"], profile, depth + 1)
    text = f"`{cond['field']}` {OP_WORDS[cond['op']]}"
    if cond["op"] not in ("exists", "missing"):
        text += " " + _value_words(cond, profile)
    return [f"{pad}- {text}"]


def build_catalogue(policies: list[Policy], profile: Profile, model: DataModel,
                    issues: list[Issue], today: date | None = None) -> str:
    today = today or date.today()
    order = {s: i for i, s in enumerate(SEVERITIES)}
    policies = sorted(policies, key=lambda p: p.id)
    reviewed = sum(1 for p in policies if (p.review or {}).get("reviewed_by"))
    out = [
        "# AML policy catalogue",
        "",
        f"Generated {today.isoformat()} from `policies/` using the **{profile.name}** country profile.",
        "This file is generated: edit the policy YAML files, then regenerate it with `amlengine catalogue`.",
        "",
        f"**Review status:** {reviewed} of {len(policies)} policies reviewed. "
        f"**Validation:** {'no problems found' if not issues else f'{len(issues)} problem(s) - see the end of this file'}.",
        "",
        "| ID | Policy | Kind | FATF | Severity | Owner | Status | Reviewed by |",
        "| --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for p in policies:
        rv = (p.review or {}).get("reviewed_by") or "-"
        out.append(f"| [{p.id}](#{p.id.lower()}) | {p.title} | {p.kind} | {', '.join(p.fatf)} | {p.severity} "
                   f"| {p.owner} | {p.status} | {rv} |")
    out.append("")

    for p in sorted(policies, key=lambda p: (p.category, order.get(p.severity, 9), p.id)):
        out += [
            f"## {p.id}",
            "",
            f"**{p.title}**  ",
            f"{p.kind.capitalize()} · FATF {', '.join(p.fatf)} · {p.severity} severity · owner: {p.owner} · "
            f"version {p.version} · {p.status}",
            "",
            p.description.strip(),
            "",
        ]
        for c in p.checks:
            out += [f"**Check `{c.id}`** on `{c.applies_to}`: {c.description}", ""]
            if c.scope:
                out.append("Applies to records where:")
                out += render_condition(c.scope, profile)
                out.append("")
            out.append("Passes when:")
            out += render_condition(c.rule, profile)
            out += ["", f"On failure: *{c.fail_message}*", ""]
        rv = p.review or {}
        out += [
            f"**Remediation:** {p.remediation.strip()}",
            "",
            f"- [{'x' if rv.get('reviewed_by') else ' '}] Reviewed by: {rv.get('reviewed_by') or '________'}"
            f" · Date: {rv.get('reviewed_on') or '________'} · Notes: {rv.get('notes') or ''}",
            "",
        ]

    out += ["## Country profile values", "",
            f"Profile `{profile.profile_id}`. Settings marked *country* or *bank* are placeholders to replace "
            "for a real jurisdiction.", "",
            "| Setting | Value | Set by | Reference |", "| --- | --- | --- | --- |"]
    for name, s in profile.settings.items():
        val = s["value"]
        if isinstance(val, dict):
            val = "; ".join(f"{k}: {_fmt(v)}" for k, v in val.items())
        elif val is None:
            val = "not used"
        else:
            val = _fmt(val)
        unit = s.get("unit")
        unit = f" {unit}" if unit and s["value"] is not None and not isinstance(s["value"], (dict, list)) else ""
        out.append(f"| `{name}` | {val}{unit} | {s['set_by']} | {s.get('reference', '')} |")
    out.append("")

    if issues:
        out += ["## Validation problems", ""] + [f"- {i}" for i in issues] + [""]
    return "\n".join(out)
