"""Gate check: compare a run's findings with the planted labels.

Phase 2 gate: every planted breach caught, every finding explained. On synthetic
data we also require no unexpected findings, so the background stays clean.
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

from .dataset import read_table


def evaluate_run(run_dir: Path, labels_path: Path) -> dict:
    results = json.loads((Path(run_dir) / "results.json").read_text())
    _, labels = read_table(labels_path)
    ran = {(s["policy_id"], s["check_id"]) for s in results["summaries"]}

    expected, ml_only, decoys = set(), [], []
    descriptions = {}
    rule_false_positive_keys = set()
    for lb in labels:
        if not lb["policy_id"]:
            (decoys if lb["expected_outcome"] == "clear" else ml_only).append(lb)
            continue
        if lb.get("ground_truth") == "legitimate":
            rule_false_positive_keys.update((lb["policy_id"], lb["check_id"], rid) for rid in lb["record_ids"].split(";"))
        for rid in lb["record_ids"].split(";"):
            key = (lb["policy_id"], lb["check_id"], rid, lb["expected_outcome"])
            expected.add(key)
            descriptions[key] = lb["description"]
    actual = {(f["policy_id"], f["check_id"], f["record_id"], f["outcome"]) for f in results["findings"]}

    not_run = sorted({(p, c) for p, c, _, _ in expected} - ran)
    expected = {k for k in expected if (k[0], k[1]) in ran}
    caught, missed, unexpected = expected & actual, expected - actual, actual - expected
    unexplained = [f["finding_id"] for f in results["findings"] if not f["message"] or not f["reasons"]]

    per_check = defaultdict(lambda: {"planted": 0, "caught": 0, "missed": 0, "unexpected": 0})
    for k in expected:
        per_check[k[:2]]["planted"] += 1
    for k in caught:
        per_check[k[:2]]["caught"] += 1
    for k in missed:
        per_check[k[:2]]["missed"] += 1
    for k in unexpected:
        per_check[k[:2]]["unexpected"] += 1

    flagged_records = defaultdict(set)
    for f in results["findings"]:
        flagged_records[f["entity"]].add(f["record_id"])
    def by_typology(group):
        rows: dict[str, dict] = {}
        for lb in group:
            ids = lb["record_ids"].split(";")
            row = rows.setdefault(lb["typology"], {"typology": lb["typology"], "cases": 0, "records": 0,
                                                   "cases_flagged_by_rules": 0, "example": lb["description"]})
            row["cases"] += 1
            row["records"] += len(ids)
            row["cases_flagged_by_rules"] += bool(set(ids) & flagged_records[lb["entity"]])
        return [rows[k] for k in sorted(rows)]

    ml_rows = by_typology(ml_only)
    decoy_rows = by_typology(decoys)
    rule_fp = sorted(k for k in caught if k[:3] in rule_false_positive_keys)

    return {
        "run_id": results["run_id"], "includes_drafts": results["includes_drafts"],
        "planted": len(expected), "caught": len(caught), "missed": sorted(missed), "unexpected": sorted(unexpected),
        "unexplained": unexplained, "not_run": not_run,
        "missed_descriptions": {"/".join(k[:3]): descriptions[k] for k in missed},
        "per_check": {f"{p}/{c}": v for (p, c), v in sorted(per_check.items())},
        "ml_only": ml_rows, "decoys": decoy_rows,
        "rule_false_positives": len(rule_fp), "rule_red_flags": sum(1 for f in results["findings"] if f["finding_type"] == "red_flag"),
        "gate_passed": not missed and not unexpected and not unexplained and not not_run,
    }


def render_evaluation(ev: dict) -> str:
    verdict = "PASSED" if ev["gate_passed"] else "NOT PASSED"
    out = [f"# Phase 2 gate check: {verdict}", "",
           f"Run `{ev['run_id']}` compared with the planted labels.", ""]
    if ev["includes_drafts"]:
        out += ["> The run used draft policies, so this proves the engine, not a signed-off compliance position.", ""]
    out += [
        f"- Planted breaches and data gaps caught: **{ev['caught']} of {ev['planted']}**",
        f"- Missed: **{len(ev['missed'])}**",
        f"- Unexpected findings (flagged but not planted): **{len(ev['unexpected'])}**",
        f"- Findings without a plain-English reason: **{len(ev['unexplained'])}**",
    ]
    if ev["not_run"]:
        out.append(f"- Labelled checks not run (policy not selected): {', '.join('/'.join(k) for k in ev['not_run'])}")
    out += ["", "| Check | Planted | Caught | Missed | Unexpected |", "| --- | ---: | ---: | ---: | ---: |"]
    for k, v in ev["per_check"].items():
        out.append(f"| {k} | {v['planted']} | {v['caught']} | {v['missed']} | {v['unexpected']} |")
    if ev["missed"]:
        out += ["", "## Missed", ""] + [f"- {'/'.join(k[:3])} ({k[3]}): {ev['missed_descriptions']['/'.join(k[:3])]}"
                                       for k in ev["missed"]]
    if ev["unexpected"]:
        out += ["", "## Unexpected", ""] + [f"- {'/'.join(k[:3])} ({k[3]})" for k in ev["unexpected"][:50]]
    out += ["", "## Patterns left for phase 3 (ML)", "",
            "No single rule is expected to catch these. A case counts as flagged if a rule flagged any of its records.", "",
            "| Pattern | Cases | Records | Cases flagged by rules | Example |", "| --- | ---: | ---: | ---: | --- |"]
    for r in ev["ml_only"]:
        out.append(f"| {r['typology']} | {r['cases']} | {r['records']} | {r['cases_flagged_by_rules']} | {r['example']} |")
    if ev["decoys"] or ev["rule_false_positives"]:
        out += ["", "## Decoys (legitimate look-alikes)", "",
                f"- Rule red flags on legitimate activity (planted, expected): **{ev['rule_false_positives']}** "
                f"of {ev['rule_red_flags']} red flags",
                "", "Decoys no rule should flag (any flag would also show above as unexpected):", "",
                "| Decoy | Cases | Cases flagged by rules | Example |", "| --- | ---: | ---: | --- |"]
        for r in ev["decoys"]:
            out.append(f"| {r['typology']} | {r['cases']} | {r['cases_flagged_by_rules']} | {r['example']} |")
    return "\n".join(out) + "\n"
