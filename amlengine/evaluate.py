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

    expected, ml_only = set(), []
    descriptions = {}
    for lb in labels:
        if not lb["policy_id"]:
            ml_only.append(lb)
            continue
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
    ml_rows = []
    for lb in ml_only:
        ids = lb["record_ids"].split(";")
        hit = sorted(set(ids) & flagged_records[lb["entity"]])
        ml_rows.append({"label_id": lb["label_id"], "typology": lb["typology"], "records": len(ids),
                        "flagged_by_rules": hit, "description": lb["description"]})

    return {
        "run_id": results["run_id"], "includes_drafts": results["includes_drafts"],
        "planted": len(expected), "caught": len(caught), "missed": sorted(missed), "unexpected": sorted(unexpected),
        "unexplained": unexplained, "not_run": not_run,
        "missed_descriptions": {"/".join(k[:3]): descriptions[k] for k in missed},
        "per_check": {f"{p}/{c}": v for (p, c), v in sorted(per_check.items())},
        "ml_only": ml_rows,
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
            "No single rule is expected to catch these. Records a rule flagged anyway are listed.", "",
            "| Label | Pattern | Records | Flagged by rules |", "| --- | --- | ---: | --- |"]
    for r in ev["ml_only"]:
        out.append(f"| {r['label_id']} | {r['description']} | {r['records']} | {', '.join(r['flagged_by_rules']) or 'none'} |")
    return "\n".join(out) + "\n"
