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
  models         list, build, validate or retrain model versions; check drift
  feedback       record an analyst's decision on an alert (feeds retraining)
  watch          the regulatory watcher: check sources, review proposals (phase 4)
  dashboard      load runs into the dashboard database, manage sign-ins, run Gate 5 (phase 5)
  api            serve the web screens and their API, run Gate 6, bundle for Vercel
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

DEFAULT_DATA = ROOT / "data"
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


def _env(args):
    from .ml import governance
    return governance.load_env(data_dir=args.data, policies_dir=args.policies, profile_path=args.profile,
                               schema_path=args.schema, phase3_path=args.phase3, audit=args.audit)


def cmd_assess(args) -> int:
    versions = env = None
    if args.ml:
        from .ml import pipeline
        env = _env(args)
        try:
            versions = pipeline.resolve_all(env, args.include_candidate_models)
        except pipeline.ModelError as exc:
            print(f"Not run: {exc}")
            return 2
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
    if versions:
        from .ml import pipeline
        out = pipeline.run_with_versions(env, versions, paths["results"].parent)
        status = lambda v: (v.get("approval") or {}).get("status", "-")
        print("ML models: " + ", ".join(f"{v['name']} ({status(v)})" for v in versions.values()))
        if any(status(v) != "approved" for v in versions.values()):
            print("TEST RUN: includes ML models that have not been approved.")
        t = out["eval"]["results"]["test"]["measure"]
        print(f"  ranked queue: {out['eval']['queue_above_cutoff']} of {out['eval']['queue_items_test']} test-window "
              f"items above the cut-off; recall {t['recall']:.1%} at {t['alerts_per_1000']:.2f} alerts per 1,000")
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
    from .evaluate import gate3, render_gate3
    ev = evaluate_run(run_dir, labels)
    text = render_evaluation(ev)
    g3 = gate3(run_dir, args.phase3)
    if g3:
        text += "\n" + render_gate3(g3)
    (run_dir / "evaluation.md").write_text(text)
    details = {"run_id": ev["run_id"], "gate_passed": ev["gate_passed"], "planted": ev["planted"],
               "caught": ev["caught"], "missed": len(ev["missed"]), "unexpected": len(ev["unexpected"]),
               "unexplained": len(ev["unexplained"])}
    if g3:
        details["gate3_passed"] = g3["verdict"]["passed"]
        details["gate3_checks"] = {k: x["value"] for k, x in g3["verdict"]["checks"].items()}
    AuditLog(args.audit).record("gate_check", getpass.getuser(), details)
    print(text)
    print(f"Wrote {run_dir / 'evaluation.md'}")
    return 0 if ev["gate_passed"] and (g3 is None or g3["verdict"]["passed"]) else 1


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


def cmd_models(args) -> int:
    from .ml import governance
    from .ml.store import list_models
    env = _env(args)
    kinds = [args.kind] if getattr(args, "kind", None) else governance.KINDS
    if args.action == "list":
        for k in governance.KINDS:
            versions = list_models(env.models_dir, k)
            if not versions:
                print(f"{k:8} no versions built")
            for m in versions:
                why = governance.approval_problems(m, env.cards_dir)
                print(f"{k:8} {m['name']:12} {m['sha256'][:12]}  " + ("APPROVED" if not why else "not approved: " + "; ".join(why)))
        return 0
    if args.action == "drift":
        r = governance.drift(env)
        text = governance.render_drift(r)
        out = args.out or ROOT / "reports" / "drift.md"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text)
        print(text)
        print(f"Wrote {out}")
        return 0
    if args.action in ("build", "retrain"):
        if args.kind is None:
            print("Name the model to build: anomaly, network, names or ranking.")
            return 2
        meta = governance.build(args.kind, env)
        print(f"Built candidate {meta['name']} ({meta['sha256'][:12]}); approved versions are unchanged.")
        r = governance.validate(args.kind, env, meta)
        print(governance.render_validation(r))
        print(f"Card: {governance.card_path(env, meta['name'])}")
        return 0
    if args.action == "validate":
        for k in kinds:
            from .ml.store import latest
            meta = latest(env.models_dir, k)
            if meta is None:
                print(f"{k}: no version built")
                continue
            r = governance.validate(k, env, meta)
            print(governance.render_validation(r))
        return 0
    return 2


def cmd_feedback(args) -> int:
    from .ml import governance
    try:
        row = governance.record_feedback(args.data, args.alert, args.decision, args.note, args.analyst or getpass.getuser(),
                                         args.audit)
    except ValueError as exc:
        print(f"Not recorded: {exc}")
        return 2
    print(f"Recorded {row['decision']} for {row['alert_id']} by {row['analyst']}; it will be used the next time the "
          "ranking model is retrained (`amlengine models retrain ranking`).")
    return 0


def _watch_cfg(args):
    from .watcher.sources import WatcherConfig
    return WatcherConfig.load(args.watcher, state_dir=args.state, drafts_dir=args.drafts)


def cmd_watch(args) -> int:
    from .watcher import review
    from .watcher.fetch import FetchError, LiveFetcher, OfflineFetcher
    from .watcher.run import run_watch
    if args.action == "gate":
        from .watcher.gate import render_gate4, run_gate
        result = run_gate(profile_path=args.profile, policies_dir=args.policies, schema_path=args.schema,
                          watcher_path=args.watcher)
        print(render_gate4(result))
        AuditLog(args.audit).record("gate_check", getpass.getuser(), {
            "gate": 4, "passed": result["passed"],
            "checks": {c["check"]: c["passed"] for c in result["checks"]}})
        return 0 if result["passed"] else 1
    cfg = _watch_cfg(args)
    if args.action == "run":
        if bool(args.live) == bool(args.offline):
            print("Choose one: --live (fetch the official sources) or --offline DIR (read local copies).")
            return 2
        try:
            fetcher = LiveFetcher(cfg.fetch) if args.live else OfflineFetcher(args.offline)
        except FetchError as e:
            print(e)
            return 2
        mode = "live" if args.live else f"offline {args.offline}"
        run = run_watch(cfg, fetcher, profile_path=args.profile, policies_dir=args.policies,
                        audit_path=args.audit, mode=mode, only=args.source)
        print(review.render_run_short(run, cfg.state_dir))
        return 1 if run["alerts"] else 0
    return review.command(args, cfg)


def cmd_dashboard(args) -> int:
    from .dashboard import cli as dcli
    return dcli.run(args)


def cmd_api(args) -> int:
    from .api import cli as acli
    return acli.run(args)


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
    p.add_argument("--ml", action="store_true", help="also run the approved phase 3 models (separate report sections)")
    p.add_argument("--include-candidate-models", action="store_true",
                   help="with --ml: use the newest models even if not approved (test runs only)")
    p.add_argument("--phase3", type=Path, default=DEFAULT_PHASE3)
    p.set_defaults(func=cmd_assess)

    p = sub.add_parser("evaluate", help="check a run against the planted labels")
    p.add_argument("--run", type=Path, help="run folder (default: the latest in reports/)")
    p.add_argument("--reports", type=Path, default=DEFAULT_REPORTS)
    p.add_argument("--labels", type=Path, help="labels CSV (default: the run's dataset labels)")
    p.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    p.add_argument("--phase3", type=Path, default=DEFAULT_PHASE3)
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

    p = sub.add_parser("models", help="list, build, validate or retrain model versions; check drift")
    _common(p)
    p.add_argument("action", choices=["list", "build", "validate", "retrain", "drift"])
    p.add_argument("kind", nargs="?", choices=["anomaly", "network", "names", "ranking"])
    p.add_argument("--data", type=Path, default=DEFAULT_DATA)
    p.add_argument("--phase3", type=Path, default=DEFAULT_PHASE3)
    p.add_argument("--out", type=Path, help="drift: where to write the report")
    p.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    p.set_defaults(func=cmd_models)

    p = sub.add_parser("feedback", help="record an analyst's decision on an alert")
    p.add_argument("alert", help="alert ID, e.g. AL00123")
    p.add_argument("decision", choices=["true_positive", "false_positive"])
    p.add_argument("--note", default="")
    p.add_argument("--analyst", help="default: your user name")
    p.add_argument("--data", type=Path, default=DEFAULT_DATA)
    p.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    p.set_defaults(func=cmd_feedback)

    p = sub.add_parser("watch", help="regulatory watcher: check sources, review proposals, run Gate 4")
    _common(p)
    p.add_argument("action", choices=["run", "list", "show", "approve", "reject", "gate"])
    p.add_argument("proposal", nargs="?", help="show/approve/reject: proposal ID, e.g. WP-0001")
    p.add_argument("--live", action="store_true", help="run: fetch the official sources named in the config")
    p.add_argument("--offline", type=Path, metavar="DIR", help="run: read local copies <DIR>/<source>.<format>")
    p.add_argument("--source", action="append", help="run: only this source (repeatable)")
    p.add_argument("--all", action="store_true", help="list: include decided proposals")
    p.add_argument("--by", help="approve/reject: the compliance officer deciding")
    p.add_argument("--note", help="approve/reject: the reason, kept on record")
    p.add_argument("--watcher", type=Path, default=ROOT / "config" / "watcher.yaml")
    p.add_argument("--state", type=Path, help="default: state_dir in the watcher config")
    p.add_argument("--drafts", type=Path, help="default: drafts_dir in the watcher config")
    p.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    p.set_defaults(func=cmd_watch)

    p = sub.add_parser("dashboard", help="the dashboard data: load runs, manage sign-ins, run Gate 5")
    p.add_argument("action", choices=["load", "serve", "users", "gate"])
    p.add_argument("rest", nargs="*", help="users: add NAME ROLE | remove NAME | list")
    p.add_argument("--config", type=Path, default=ROOT / "config" / "dashboard.yaml")
    p.set_defaults(func=cmd_dashboard)

    p = sub.add_parser("api", help="the web API behind the new screens in web/ (phase 6)")
    p.add_argument("action", choices=["serve", "gate", "bundle"])
    p.add_argument("--config", type=Path, default=ROOT / "config" / "dashboard.yaml")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--demo", type=Path, nargs="?", const=ROOT / "dashboard" / "demo", metavar="DIR",
                   help="run on a separate copy with invented watcher proposals (default DIR: dashboard/demo)")
    p.add_argument("--no-web", action="store_true", help="serve the API only, not the built screens in web/dist")
    p.add_argument("--skip-build", action="store_true",
                   help="gate, bundle: use the existing web/dist instead of building")
    p.add_argument("--out", type=Path, default=ROOT / "build" / "vercel",
                   help="bundle: the folder to deploy to Vercel (default build/vercel)")
    p.set_defaults(func=cmd_api)

    p = sub.add_parser("audit-verify", help="confirm the audit log has not been altered")
    p.add_argument("--audit", type=Path, default=DEFAULT_AUDIT)
    p.set_defaults(func=cmd_audit_verify)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
