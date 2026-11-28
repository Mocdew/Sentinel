"""Reading and validating a dataset (one CSV per entity) against the data model."""
from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path

from .config import DataModel, FieldSpec

LABEL_COLUMNS = ["label_id", "typology", "policy_id", "check_id", "entity", "expected_outcome",
                 "record_ids", "related_ids", "description"]
OUTCOMES = {"fail", "insufficient_evidence", "detect"}


def read_table(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with Path(path).open(newline="") as fh:
        reader = csv.DictReader(fh)
        rows = list(reader)
        return list(reader.fieldnames or []), rows


def _type_ok(spec: FieldSpec, raw: str) -> bool:
    try:
        if spec.type == "date":
            date.fromisoformat(raw)
        elif spec.type == "datetime":
            datetime.fromisoformat(raw)
        elif spec.type == "number":
            float(raw)
        elif spec.type == "integer":
            int(raw)
        elif spec.type == "boolean":
            return raw in ("true", "false")
        elif spec.type == "enum":
            return raw in spec.values
        return True
    except ValueError:
        return False


def validate_dataset(data_dir: Path, model: DataModel, max_per_kind: int = 5) -> tuple[dict[str, int], list[str]]:
    """Check every table against the data model. Returns (row counts, problems)."""
    data_dir = Path(data_dir)
    problems: list[str] = []
    counts: dict[str, int] = {}
    keys: dict[str, set[str]] = {}
    tables: dict[str, list[dict[str, str]]] = {}

    for name, ent in model.entities.items():
        path = data_dir / f"{name}.csv"
        if not path.exists():
            problems.append(f"{name}: file {path.name} is missing")
            continue
        columns, rows = read_table(path)
        expected = [f for f, s in ent.fields.items() if not s.derived]
        if set(columns) != set(expected):
            miss, extra = set(expected) - set(columns), set(columns) - set(expected)
            problems.append(f"{name}: columns differ (missing {sorted(miss)}, unexpected {sorted(extra)})")
            continue
        counts[name] = len(rows)
        tables[name] = rows
        seen: set[str] = set()
        shown: dict[str, int] = {}

        def report(kind: str, msg: str) -> None:
            shown[kind] = shown.get(kind, 0) + 1
            if shown[kind] <= max_per_kind:
                problems.append(f"{name}: {msg}")

        for i, row in enumerate(rows, 2):  # line 1 is the header
            k = row[ent.key]
            if k in seen:
                report("dupkey", f"line {i}: duplicate {ent.key} {k}")
            seen.add(k)
            for fname in expected:
                spec, raw = ent.fields[fname], row[fname]
                if raw == "":
                    if spec.required:
                        report(f"req:{fname}", f"line {i}: {fname} is required")
                    continue
                if not _type_ok(spec, raw):
                    report(f"type:{fname}", f"line {i}: {fname}={raw!r} is not a valid {spec.type}")
        keys[name] = seen
        for kind, n in shown.items():
            if n > max_per_kind:
                problems.append(f"{name}: ... {n - max_per_kind} more '{kind}' problems")

    for name, ent in model.entities.items():
        for rel, r in ent.relations.items():
            if name not in tables or r["entity"] not in keys:
                continue
            bad = [row[r["via"]] for row in tables[name] if row[r["via"]] and row[r["via"]] not in keys[r["entity"]]]
            if bad:
                problems.append(f"{name}.{r['via']}: {len(bad)} value(s) not found in {r['entity']} (e.g. {bad[0]})")
    return counts, problems


def validate_labels(data_dir: Path, model: DataModel, policies) -> tuple[list[dict[str, str]], list[str]]:
    """Check the planted-case labels point at real policies, checks and records."""
    data_dir = Path(data_dir)
    path = data_dir / "labels" / "planted_cases.csv"
    if not path.exists():
        return [], [f"labels file {path} is missing"]
    columns, rows = read_table(path)
    if columns != LABEL_COLUMNS:
        return rows, [f"labels: columns should be {LABEL_COLUMNS}"]
    checks = {(p.id, c.id): c.applies_to for p in policies for c in p.checks}
    policy_ids = {p.id for p in policies}
    keys: dict[str, set[str]] = {}
    for name, ent in model.entities.items():
        f = data_dir / f"{name}.csv"
        if f.exists():
            keys[name] = {r[ent.key] for r in read_table(f)[1]}
    problems = []
    for row in rows:
        lid = row["label_id"]
        if row["expected_outcome"] not in OUTCOMES:
            problems.append(f"{lid}: unknown expected_outcome {row['expected_outcome']!r}")
        if row["entity"] not in keys:
            problems.append(f"{lid}: unknown entity {row['entity']!r}")
            continue
        if row["policy_id"]:
            if row["policy_id"] not in policy_ids:
                problems.append(f"{lid}: unknown policy {row['policy_id']}")
            elif (row["policy_id"], row["check_id"]) not in checks:
                problems.append(f"{lid}: policy {row['policy_id']} has no check {row['check_id']!r}")
            elif checks[(row["policy_id"], row["check_id"])] != row["entity"]:
                problems.append(f"{lid}: check {row['check_id']} runs on {checks[(row['policy_id'], row['check_id'])]}, "
                                f"label says {row['entity']}")
        elif row["expected_outcome"] != "detect":
            problems.append(f"{lid}: a label without a policy must expect 'detect'")
        ids = [x for x in row["record_ids"].split(";") if x]
        if not ids:
            problems.append(f"{lid}: no record_ids")
        missing = [x for x in ids if x not in keys[row["entity"]]]
        if missing:
            problems.append(f"{lid}: record(s) not found in {row['entity']}: {missing[:3]}")
    return rows, problems
