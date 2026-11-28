"""Per-run outputs: results.json (complete, machine-readable), findings.csv
(for analysts and spreadsheets) and report.md (for people)."""
from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path

from .engine import CheckSummary, Finding
from .policies import SEVERITIES

MAX_PER_CHECK = 25  # findings shown per check in report.md; findings.csv always has all of them
CSV_COLUMNS = ["finding_id", "policy_id", "check_id", "kind", "finding_type", "severity", "entity", "record_id",
               "message", "reasons", "owner", "remediation", "policy_version", "policy_status"]


def totals(summaries: list[CheckSummary], findings: list[Finding]) -> dict:
    control = [s for s in summaries if s.kind == "control"]
    applicable = sum(s.applicable for s in control)
    passed = sum(s.passed for s in control)
    by_type = defaultdict(int)
    for f in findings:
        by_type[f.finding_type] += 1
    return {
        "breaches": by_type["breach"], "red_flags": by_type["red_flag"],
        "insufficient_evidence": by_type["insufficient_evidence"],
        "control_records_checked": applicable, "control_records_passed": passed,
        "control_pass_rate": round(passed / applicable, 6) if applicable else None,
        "policies_with_breaches": len({f.policy_id for f in findings if f.finding_type == "breach"}),
    }


def write_run(out_dir: Path, run: dict, summaries: list[CheckSummary], findings: list[Finding]) -> dict[str, Path]:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    order = {s: i for i, s in enumerate(SEVERITIES)}
    findings = sorted(findings, key=lambda f: (order[f.severity], f.policy_id, f.check_id, f.record_id))
    results = {**run, "summaries": [s.to_dict() for s in summaries], "findings": [f.to_dict() for f in findings]}

    paths = {"results": out_dir / "results.json", "findings": out_dir / "findings.csv", "report": out_dir / "report.md"}
    paths["results"].write_text(json.dumps(results, indent=2) + "\n")
    with paths["findings"].open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(CSV_COLUMNS)
        for f in findings:
            d = f.to_dict()
            d["reasons"] = " | ".join(f.reasons)
            w.writerow([d[c] for c in CSV_COLUMNS])
    paths["report"].write_text(render_markdown(run, summaries, findings))
    return paths


def _pct(n: int, d: int) -> str:
    return f"{100 * n / d:.1f}%" if d else "-"


def render_markdown(run: dict, summaries: list[CheckSummary], findings: list[Finding]) -> str:
    t = run["totals"]
    pols = run["policies"]
    drafts = [p for p in pols if p["status"] != "active"]
    data = run["data"]
    man = data.get("manifest") or {}
    out = ["# AML compliance assessment", ""]
    if drafts:
        out += [f"> **Draft policies.** This run includes {len(drafts)} policies that have not been signed off "
                f"({', '.join(p['id'] for p in drafts)}). Treat the results as a test, not as a compliance position.", ""]
    source = data["path"]
    if man:
        source += f" (synthetic, seed {man.get('seed')}, generated as of {man.get('as_of')})"
    out += [
        "| | |", "| --- | --- |",
        f"| Run | `{run['run_id']}` |",
        f"| Assessed as of | {run['as_of']} |",
        f"| Generated | {run['generated_at']} |",
        f"| Data | {source} |",
        f"| Country profile | {run['profile']['name']} (`{run['profile']['id']}`) |",
        f"| Policies | {len(pols)} ({len(pols) - len(drafts)} signed off, {len(drafts)} draft) |",
        "",
        "## Summary",
        "",
        f"- **{t['breaches']} control breaches** across {t['policies_with_breaches']} policies",
        f"- **{t['red_flags']} red flags** from detection policies, to be investigated",
        f"- **{t['insufficient_evidence']} records with insufficient evidence** (data needed for a check is missing)",
        f"- Control checks: {t['control_records_passed']:,} of {t['control_records_checked']:,} applicable records pass "
        f"({_pct(t['control_records_passed'], t['control_records_checked'])})",
        "",
        "## Results by check",
        "",
        "| Policy | Check | Kind | Severity | Applicable | Pass | Fail | Insufficient | Pass rate |",
        "| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for s in summaries:
        out.append(f"| {s.policy_id} | {s.check_id} | {s.kind} | {s.severity} | {s.applicable:,} | {s.passed:,} | "
                   f"{s.failed:,} | {s.insufficient:,} | {_pct(s.passed, s.applicable)} |")
    out += ["", "## Findings", ""]
    if not findings:
        out += ["No findings.", ""]
    titles = {p["id"]: p["title"] for p in pols}
    by_check: dict[tuple, list[Finding]] = defaultdict(list)
    for f in findings:
        by_check[(f.severity, f.policy_id, f.check_id)].append(f)
    current = None
    for (sev, pid, cid), group in by_check.items():
        if sev != current:
            out += [f"### {sev.capitalize()}", ""]
            current = sev
        first = group[0]
        out += [f"#### {pid} · {titles.get(pid, '')} · `{cid}`", "",
                f"{len(group)} finding(s) · owner: {first.owner} · FATF {', '.join(first.fatf)}  ",
                f"**Fix:** {first.remediation}", ""]
        for f in group[:MAX_PER_CHECK]:
            label = {"breach": "Breach", "red_flag": "Red flag", "insufficient_evidence": "Insufficient evidence"}[f.finding_type]
            out.append(f"- **{label}:** {f.message}")
            out += [f"    - {r}" for r in f.reasons]
        if len(group) > MAX_PER_CHECK:
            out.append(f"- ... and {len(group) - MAX_PER_CHECK} more in findings.csv")
        out.append("")
    return "\n".join(out)
