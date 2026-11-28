"""Command line: amlengine <command>.

  validate       check every policy file against the data model and country profile
  catalogue      write the policy review pack to docs/policy_catalogue.md
  generate       create a synthetic dataset with planted, labelled cases
  check-data     check a dataset and its labels against the data model and policies
"""
from __future__ import annotations

import argparse
import sys
from collections import Counter
from datetime import date
from pathlib import Path

from .catalogue import build_catalogue
from .config import DEFAULT_POLICIES, DEFAULT_PROFILE, DEFAULT_SCHEMA, ROOT, DataModel, Profile
from .dataset import validate_dataset, validate_labels
from .generator import generate
from .policies import validate_policies

DEFAULT_DATA = ROOT / "data" / "synthetic"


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
    p.add_argument("--customers", type=int, default=600)
    p.add_argument("--days", type=int, default=90)
    p.set_defaults(func=cmd_generate)

    p = sub.add_parser("check-data", help="check a dataset and its labels")
    _common(p)
    p.add_argument("--data", type=Path, default=DEFAULT_DATA)
    p.set_defaults(func=cmd_check_data)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
