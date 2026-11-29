"""Command line: amlengine <command>.

  validate       check every policy file against the data model and country profile
  catalogue      write the policy review pack to docs/policy_catalogue.md
  generate       create a synthetic dataset with planted, labelled cases
  check-data     check a dataset and its labels against the data model and policies
  assess         run the policies over a dataset and write a report (phase 2)
  evaluate       check a run against the planted labels: the phase 2 gate
  audit-verify   confirm the audit log has not been altered
  baseline       measure rules alone on the test window: what phase 3 must beat
  benchmark-load read a copy of the IBM AML dataset (skips if the file is absent)
  ml             train or run a phase 3 model and add its flags to a run's report
"""
from __future__ import annotations

import argparse
import getpass
import json
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from .audit import AuditLog
from .catalogue import build_catalogue
from .config import DEFAULT_PHASE3, DEFAULT_POLICIES, DEFAULT_PROFILE, DEFAULT_SCHEMA, ROOT, DataModel, Phase3Config, Profile
from .dataset import validate_dataset, validate_labels
from .evaluate import evaluate_run, render_evaluation
from .generator import generate
from .policies import validate_policies
from .runner import RunError, run_assessment

DEFAULT_DATA = ROOT / "data" / "synthetic"
DEFAULT_REPORTS = ROOT / "reports"
DEFAULT_AUDIT = ROOT / "audit" / "audit_log.jsonl"


def _common(p: argparse.ArgumentParser) -> None:
    p.add_argument("--policies", type=Path, default=DEFAULT_POLICIES)
    p.add_argument("--profile", type=Path, default=DEFAULT_PROFILE)
    p.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)


def _load(args):
    model = DataModel.load(args.schema)
    profile = Profile.load(args.profile)
    policies, issues = validate_policies(args.policies, model, profile)
    return model, profile, policies, issues


def cmd_validate(args) -> int:
    _, profile, policies, issues = _load(args)
    bad = {str(i).split("/")[0].split(":")[0] for i in issues}
    for p in sorted(policies, key=lambda p: p.id):
        mark = "PROBLEM" if p.id in bad else "ok"
        print(f"  {mark:7} {p.id:7} {p.status:6} {len(p.checks)} check(s)  {p.title}")
    print(f"\n{len(policies)} policies, profile '{profile.profile_id}'.")
    if issues:
        print(f"{len(issues)} problem(s):")
        for i in issues:
            print(f"  - {i}")
        return 1
    print("No problems found.")
    return 0


def cmd_catalogue(args) -> int:
    model, profile, policies, issues = _load(args)
    text = build_catalogue(policies, profile, model, issues)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(text)
    print(f"Wrote {args.out} ({len(policies)} policies, {len(issues)} validation problem(s)).")
    return 1 if issues else 0


def cmd_generate(args) -> int:
    model = DataModel.load(args.schema)
    profile = Profile.load(args.profile)
    as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()
    manifest = generate(args.out, profile, model, seed=args.seed, as_of=as_of,
                        n_customers=args.customers, days=args.days)
    print(f"Wrote synthetic dataset to {args.out} (seed {args.seed}, as of {as_of}).")
    for name, n in manifest["row_counts"].items():
        print(f"  {name:18} {n:>7,} rows")
    print(f"  {manifest['labels']} planted cases: " +
          ", ".join(f"{k} {v}" for k, v in manifest["labels_by_policy"].items()))
    return 0


def cmd_check_data(args) -> int:
    model, _, policies, issues = _load(args)
    counts, problems = validate_dataset(args.data, model)
    labels, label_problems = validate_labels(args.data, model, policies)
    for name, n in counts.items():
        print(f"  {name:18} {n:>7,} rows")
    by_policy = Counter(r["policy_id"] or "ML-only" for r in labels)
    covered = {p.id for p in policies} - set(by_policy)
    print(f"  {len(labels)} labels: " + ", ".join(f"{k} {v}" for k, v in sorted(by_policy.items())))
    if covered:
        print(f"  Policies with no planted case: {', '.join(sorted(covered))}")
    all_problems = problems + label_problems + [f"policy: {i}" for i in issues]
    if all_problems:
        print(f"\n{len(all_problems)} problem(s):")
        for p in all_problems:
            print(f"  - {p}")
        return 1
    print("\nDataset and labels are consistent with the data model and policies.")
    return 0


def cmd_assess(args) -> int:
    try:
        run, paths = run_assessment(data_dir=args.data, policies_dir=args.policies, profile_path=args.profile,
                                    schema_path=args.schema, out_root=args.out, audit_path=args.audit,
                                    as_of=date.fromisoformat(args.as_of) if args.as_of else None,
                                    include_drafts=args.include_drafts)
    except RunError as exc:
        print(f"Not run: {exc}")
        return 2
    t = run["totals"]
    if run["includes_drafts"]:
        print("TEST RUN: includes draft policies that have not been signed off.")
    print(f"Run {run['run_id']} (as of {run['as_of']}, {len(run['policies'])} policies)")
    print(f"  {t['breaches']} control breaches, {t['red_flags']} red flags, "
          f"{t['insufficient_evidence']} with insufficient evidence")
    print(f"  control checks: {t['control_records_passed']:,} of {t['control_records_checked']:,} records pass")
    for p in paths.values():
        print(f"  wrote {p}")
    return 0


def _latest_run(root: Path) -> Path | None:
    runs = sorted(p for p in Path(root).glob("run-*") if (p / "results.json").exists())
    return runs[-1] if runs else None


def cmd_evaluate(args) -> int:
    run_dir = args.run or _latest_run(args.reports)
    if run_dir is None:
        print("No runs found. Run `amlengine assess` first.")
        return 2
    labels = args.labels
    if labels is None:
        data_path = Path(json.loads((run_dir / "results.json").read_text())["data"]["path"])
        labels = data_path / "labels" / "planted_cases.csv"
    ev = evaluate_run(run_dir, labels)
    text = render_evaluation(ev)
    (run_dir / "evaluation.md").write_text(text)
    AuditLog(args.audit).record("gate_check", getpass.getuser(), {
        "run_id": ev["run_id"], "gate_passed": ev["gate_passed"], "planted": ev["planted"],
        "caught": ev["caught"], "missed": len(ev["missed"]), "unexpected": len(ev["unexpected"]),
        "unexplained": len(ev["unexplained"])})
    print(text)
    print(f"Wrote {run_dir / 'evaluation.md'}")
    return 0 if ev["gate_passed"] else 1


def cmd_baseline(args) -> int:
    from .baseline import compute_baseline, render_baseline, write_baseline
    result = compute_baseline(data_dir=args.data, policies_dir=args.policies, profile_path=args.profile,
                              schema_path=args.schema, phase3_path=args.phase3, split=args.window)
    out = args.out or ROOT / Phase3Config.load(args.phase3).get("measurement.baseline_file")
    write_baseline(result, out, args.audit)
    print(render_baseline(result))
    print(f"Wrote {out}")
    return 0


def cmd_benchmark_load(args) -> int:
    from .benchmarks.ibm import load_ibm
    data = load_ibm(args.path, limit=args.limit)
    if data is None:
        print(f"IBM dataset not found at {args.path}: skipped. Download it yourself (check its licence first) "
              "and pass --path.")
        return 0
    accounts = {t["account_id"] for t in data.transactions}
    print(f"Read {data.rows_read:,} IBM payments from {data.path}: {len(data.transactions):,} transactions "
          f"on {len(accounts):,} accounts; {data.laundering_rows:,} payments labelled laundering.")
    return 0


def _run_dir(args) -> Path | None:
    return args.run or _latest_run(args.reports)


def cmd_ml(args) -> int:
    from .ml import pipeline
    run_dir = _run_dir(args)
    if run_dir is None:
        print("No runs found. Run `amlengine assess` first: ML flags are added to a run's report.")
        return 2
    try:
        if args.model == "ranking":
            out = pipeline.run_ranking(data_dir=args.data, run_dir=run_dir, profile_path=args.profile,
                                       schema_path=args.schema, phase3_path=args.phase3, policies_dir=args.policies,
                                       audit=args.audit, retrain=args.retrain, ibm_path=args.ibm)
            print(out["text"])
            print(f"Wrote the ranked queue, priorities and flags to {run_dir}")
            return 0
        text = pipeline.run_model(args.model, data_dir=args.data, run_dir=run_dir, profile_path=args.profile,
                                  schema_path=args.schema, phase3_path=args.phase3, audit=args.audit,
                                  retrain=args.retrain, split=args.window)
    except pipeline.ModelError as exc:
        print(f"Not run: {exc}")
        return 2
    print(text)
    return 0


def cmd_audit_verify(args) -> int:
    ok, n, why = AuditLog(args.audit).verify()
    print(("Audit log intact: " if ok else "AUDIT LOG ALTERED: ") + why)
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="amlengine", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("validate", help="check policy files")
    _common(p)
    p.set_defaults(func=cmd_validate)

    p = sub.add_parser("catalogue", help="write the policy review pack")
    _common(p)
    p.add_argument("--out", type=Path, default=ROOT / "docs" / "policy_catalogue.md")
    p.set_defaults(func=cmd_catalogue)

    p = sub.add_parser("generate", help="create a synthetic dataset")
    _common(p)
    p.add_argument("--out", type=Path, default=DEFAULT_DATA)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--as-of", help="assessment date, YYYY-MM-DD (default: today)")
    p.add_argument("--customers", type=int, default=1200)
    p.add_argument("--days", type=int, default=90)
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("check-data", help="check a dataset and its labels")
    _common(p)
    p.add_argument("--data", type=Path, default=DEFAULT_DATA)
    p.set_defaults(func=cmd_check_data)

    p = sub.add_parser("assess", help="run the policies and write a report")
    _common(p)
    p.add_argument("--data", type=Path, default=DEFAULT_DATA)
    p.add_argument("--out", type=Path, default=DEFAULT_REPORTS)
    p.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    p.add_argument("--as-of", help="assessment date, YYYY-MM-DD (default: the dataset's as-of date)")
    p.add_argument("--include-drafts", action="store_true",
                   help="also run policies that have not been signed off (test runs only)")
    p.set_defaults(func=cmd_assess)

    p = sub.add_parser("evaluate", help="check a run against the planted labels")
    p.add_argument("--run", type=Path, help="run folder (default: the latest in reports/)")
    p.add_argument("--reports", type=Path, default=DEFAULT_REPORTS)
    p.add_argument("--labels", type=Path, help="labels CSV (default: the run's dataset labels)")
    p.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    p.set_defaults(func=cmd_evaluate)

    p = sub.add_parser("baseline", help="measure rules alone on the test window")
    _common(p)
    p.add_argument("--data", type=Path, default=DEFAULT_DATA)
    p.add_argument("--phase3", type=Path, default=DEFAULT_PHASE3)
    p.add_argument("--window", choices=["train", "validation", "test"], help="default: measurement.window in config")
    p.add_argument("--out", type=Path, help="default: measurement.baseline_file in config")
    p.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    p.set_defaults(func=cmd_baseline)

    p = sub.add_parser("benchmark-load", help="read the IBM AML dataset from a file you supply")
    p.add_argument("--path", type=Path, help="path to an IBM *_Trans.csv file")
    p.add_argument("--limit", type=int, help="read at most this many payments")
    p.set_defaults(func=cmd_benchmark_load)

    p = sub.add_parser("ml", help="train or run a phase 3 model; its flags go in a run's report")
    _common(p)
    p.add_argument("model", choices=["anomaly", "network", "names", "ranking"])
    p.add_argument("--data", type=Path, default=DEFAULT_DATA)
    p.add_argument("--phase3", type=Path, default=DEFAULT_PHASE3)
    p.add_argument("--run", type=Path, help="run folder (default: the latest in reports/)")
    p.add_argument("--reports", type=Path, default=DEFAULT_REPORTS)
    p.add_argument("--window", choices=["validation", "test"], default="test")
    p.add_argument("--retrain", action="store_true", help="train a new version even if one exists")
    p.add_argument("--ibm", type=Path, help="ranking: an IBM AML transactions file to benchmark on, if you have one")
    p.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    p.set_defaults(func=cmd_ml)

    p = sub.add_parser("audit-verify", help="confirm the audit log has not been altered")
    p.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    p.set_defaults(func=cmd_audit_verify)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
