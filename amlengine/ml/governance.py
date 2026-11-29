"""Model governance: versions, cards, validation, approval, drift and analyst feedback.

Model risk practice (in the style of US Fed SR 11-7): every model version is
documented, validated on held-out data against agreed pass marks, compared with
the version before, and used only after a person approves it in its card. The
same sign-off pattern as policies: the owner edits the card's header.

Each of the four models is a versioned file under models/ whose hash is logged:
  anomaly  - Isolation Forest per segment, with its flag threshold
  network  - the network detection settings
  names    - the name matching settings and the threshold tuned for them
  ranking  - the LightGBM ranker, its calibration and queue cut-off
"""
from __future__ import annotations

import csv
import getpass
import json
from copy import deepcopy
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import yaml

from ..audit import AuditLog
from ..config import ROOT, DataModel, Phase3Config, Profile
from ..data import Dataset
from .store import latest, list_models, load_model, save_model
from .truth import Truth, load_truth

KINDS = ["anomaly", "network", "names", "ranking"]
SIGN_OFF = ("status", "approved_by", "approved_on", "notes")

PURPOSE = {
    "anomaly": "Flag customers whose recent behaviour is unusual for people or businesses like them.",
    "network": "Find mule rings and circular flows in the payments between accounts.",
    "names": "Find customers and wire parties whose names may be a sanctions list entry that screening let through.",
    "ranking": "Put the alerts, rule red flags and ML flags most likely to be real at the top of the analysts' queue.",
}
METHOD = {
    "anomaly": "Isolation Forest, one per segment (people, businesses), on behaviour features from the train window. "
               "The score is the share of training customer-days that look less unusual. The flag threshold is set "
               "on the validation window from an alert budget. Reasons: SHAP, top three feature families.",
    "network": "Directed graph of accounts and completed payments. Time-ordered cycles (3-6 hops, amounts kept, "
               "back within N days), fan-in hubs fed by new, low-history or pass-through accounts, and clusters of "
               "new accounts with shared counterparties. Points-based score; one household scores lower.",
    "names": "Clean-up (case, accents, honorifics, legal suffixes) and a transliteration skeleton; best of "
             "Jaro-Winkler, token-sort, word-by-word and dropped-middle-name similarity against names and aliases; "
             "date of birth and country adjust the score. Threshold tuned for recall on every window but test.",
    "ranking": "LightGBM on the analysts' decisions in the train window, tuned and isotonic-calibrated on "
               "validation. Features: behaviour, anomaly score, network, name similarity, recent rule red flags and "
               "source, all known when the item was raised. Reasons: SHAP. Cut-off chosen on validation.",
}
LIMITS = {
    "anomaly": ["Unusual is not the same as suspicious: most flags will be legitimate changes in behaviour.",
                "Isolation Forest only isolates what its trees split on; a compact feature set is used for that reason.",
                "Trained and measured on synthetic data; real behaviour is noisier."],
    "network": ["In the synthetic data ordinary customers never pay each other, so almost every structure found is "
                "planted: precision there is far higher than it would be in a bank.",
                "Sees only accounts at this bank; rings that run through other banks show up as external counterparties.",
                "Thresholds are set by hand, not learned."],
    "names": ["The sanctions list is fictitious; transliteration rules cover Latin-script variants only.",
              "Genuine namesakes with the same date of birth are still flagged: that is the price of recall.",
              "Date of birth and country weights are set by hand."],
    "ranking": ["Labels are analyst decisions, about 5% of which are wrong in the synthetic history.",
                "Learns from scenario alerts only; rule red flags and ML flags are scored by what their features "
                "share with those alerts.",
                "The anomaly model it uses was fitted on the whole train window (no labels involved).",
                "Trained and measured on synthetic data."],
}


class NotApproved(Exception):
    pass


@dataclass
class Env:
    data_dir: Path
    ds: Dataset
    profile: Profile
    cfg: Phase3Config
    truth: Truth
    policies: list
    models_dir: Path
    cards_dir: Path
    audit: Path | None
    policies_dir: Path
    profile_path: Path
    schema_path: Path
    phase3_path: Path


def load_env(*, data_dir, policies_dir, profile_path, schema_path, phase3_path, audit) -> Env:
    from ..policies import validate_policies
    cfg = Phase3Config.load(phase3_path)
    model_def, profile = DataModel.load(schema_path), Profile.load(profile_path)
    policies, issues = validate_policies(policies_dir, model_def, profile)
    if issues:
        raise ValueError("policy files have problems; run `amlengine validate`")
    ds = Dataset.load(data_dir, model_def)
    apply_feedback(ds, data_dir)
    return Env(Path(data_dir), ds, profile, cfg, load_truth(data_dir, cfg), policies, ROOT / cfg.get("models_dir"),
               ROOT / cfg.get("governance.cards_dir"), audit, Path(policies_dir), Path(profile_path),
               Path(schema_path), Path(phase3_path))


def with_section(cfg: Phase3Config, name: str, value) -> Phase3Config:
    data = deepcopy(cfg.data)
    data[name] = value
    return Phase3Config(data, cfg.path)


# ---------------------------------------------------------------- feedback
FEEDBACK_COLUMNS = ["alert_id", "decision", "note", "analyst", "recorded_at"]
DECISIONS = {"true_positive": "suspicious", "false_positive": "not_suspicious"}


def feedback_path(data_dir: Path) -> Path:
    return Path(data_dir) / "feedback" / "analyst_decisions.csv"


def record_feedback(data_dir: Path, alert_id: str, decision: str, note: str, analyst: str, audit: Path | None) -> dict:
    """Append an analyst's decision on an alert to the alert history and the audit log."""
    from ..dataset import read_table
    if decision not in DECISIONS:
        raise ValueError(f"decision must be one of {sorted(DECISIONS)}")
    alerts = {a["alert_id"] for a in read_table(Path(data_dir) / "alerts.csv")[1]}
    if alert_id not in alerts:
        raise ValueError(f"no alert {alert_id} in {data_dir}")
    path = feedback_path(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    new = not path.exists()
    row = {"alert_id": alert_id, "decision": decision, "note": note or "", "analyst": analyst,
           "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    with path.open("a", newline="") as fh:
        w = csv.DictWriter(fh, FEEDBACK_COLUMNS)
        if new:
            w.writeheader()
        w.writerow(row)
    if audit:
        AuditLog(audit).record("analyst_feedback", analyst, row)
    return row


def apply_feedback(ds: Dataset, data_dir: Path) -> int:
    """Later analyst decisions replace the history's: the training labels come from the latest decision."""
    from ..dataset import read_table
    path = feedback_path(data_dir)
    if not path.exists():
        return 0
    latest_by = {r["alert_id"]: r for r in read_table(path)[1]}
    n = 0
    for a in ds.tables["alerts"]:
        r = latest_by.get(a["alert_id"])
        if r:
            a["decision"] = DECISIONS[r["decision"]]
            a["decision_date"] = a["decision_date"] or date.fromisoformat(r["recorded_at"][:10])
            n += 1
    return n


# ---------------------------------------------------------------- building versions
def build(kind: str, env: Env, uses: dict | None = None) -> dict:
    """Train or tune a new candidate version and save it. Never touches approved versions."""
    from . import anomaly, names
    cfg, as_of = env.cfg, env.truth.as_of
    owner = env.cfg.get(f"governance.owners.{kind}")
    common = {"purpose": PURPOSE[kind], "method": METHOD[kind], "owner": owner, "status": "candidate",
              "data_file_hashes": env.ds.file_hashes, "as_of": as_of.isoformat()}
    if kind == "anomaly":
        model, _, _ = anomaly.run(env.ds, env.profile, cfg, as_of, split="validation")
        meta = anomaly.save(model, cfg, env.models_dir, env.ds, as_of, None)
        meta.update({k: v for k, v in common.items() if k not in meta})
        _rewrite_meta(env.models_dir, meta)
    elif kind == "network":
        meta = save_model(env.models_dir, "network", {"config": cfg.get("network")},
                          {**common, "settings": cfg.get("network")})
    elif kind == "names":
        cands = names.score_all(env.ds, cfg, as_of)
        thr = names.choose_threshold(cands, env.truth, cfg.get("names.tune_windows"), cfg)
        meta = save_model(env.models_dir, "names", {"config": cfg.get("names"), "threshold": thr},
                          {**common, "settings": cfg.get("names"), "threshold": thr})
    elif kind == "ranking":
        from .pipeline import run_with_versions
        uses = uses or {k: resolve(k, env, allow_candidates=True) for k in ("anomaly", "network", "names")}
        out = run_with_versions(env, {**uses, "ranking": None}, run_dir=None)
        meta = out["versions"]["ranking"]
    else:
        raise ValueError(kind)
    if env.audit:
        AuditLog(env.audit).record("ml_model_built", getpass.getuser(), {
            "model": meta["name"], "file": meta["file"], "sha256": meta["sha256"], "status": "candidate"})
    return meta


def _rewrite_meta(models_dir: Path, meta: dict) -> None:
    (Path(models_dir) / f"{meta['name']}.json").write_text(json.dumps(meta, indent=2, default=str) + "\n")


# ---------------------------------------------------------------- cards and approval
def card_path(env_or_dir, name: str) -> Path:
    d = env_or_dir.cards_dir if isinstance(env_or_dir, Env) else Path(env_or_dir)
    return d / f"{name}.md"


def read_sign_off(path: Path) -> dict:
    if not path.exists():
        return {}
    text = path.read_text()
    if not text.startswith("---\n"):
        return {}
    return yaml.safe_load(text[4:text.index("\n---", 4)]) or {}


def approval_problems(meta: dict, cards_dir: Path) -> list[str]:
    """Why a version may not be used (empty if it is approved)."""
    head = read_sign_off(card_path(cards_dir, meta["name"]))
    if not head:
        return ["no model card"]
    problems = []
    if head.get("status") != "approved":
        problems.append(f"status is {head.get('status', 'not set')!r}, not 'approved'")
    if head.get("status") == "approved" and not (head.get("approved_by") and head.get("approved_on")):
        problems.append("approved without approved_by and approved_on")
    if head.get("sha256") != meta["sha256"]:
        problems.append("the card was approved for a different model file (hash differs)")
    if head.get("validation") != "passed":
        problems.append(f"validation is {head.get('validation', 'not run')!r}, not 'passed'")
    return problems


def resolve(kind: str, env: Env, allow_candidates: bool = False) -> dict:
    """The newest approved version; with allow_candidates, the newest version of any status."""
    versions = list_models(env.models_dir, kind)
    if not versions:
        raise NotApproved(f"no {kind} model has been built (run `amlengine models build {kind}`)")
    approved = [m for m in versions if not approval_problems(m, env.cards_dir)]
    if approved:
        return {**approved[-1], "approval": read_sign_off(card_path(env, approved[-1]["name"]))}
    if allow_candidates:
        return {**versions[-1], "approval": {"status": "candidate (not approved: test run only)"}}
    why = "; ".join(approval_problems(versions[-1], env.cards_dir))
    raise NotApproved(f"{kind}: no approved version ({versions[-1]['name']}: {why}). Approve it in its card, or run "
                      "with --include-candidate-models as a test")


def write_card(env: Env, meta: dict, validation: dict | None = None) -> Path:
    path = card_path(env, meta["name"])
    path.parent.mkdir(parents=True, exist_ok=True)
    old = read_sign_off(path)
    head = {"model": meta["kind"], "version": meta["name"], "sha256": meta["sha256"],
            "validation": (validation or {}).get("verdict", old.get("validation", "not run"))}
    for k in SIGN_OFF:
        head[k] = old.get(k) if old.get("sha256") == meta["sha256"] else None
    head["status"] = head["status"] or "candidate"
    kind = meta["kind"]
    settings = meta.get("settings") or {}
    v = validation or {}
    lines = ["---", yaml.safe_dump(head, sort_keys=False).strip(), "---", "",
             f"# Model card: {meta['name']}", "",
             "| | |", "| --- | --- |",
             f"| Model | {kind} |", f"| Version | {meta['name']} (file `{meta['file']}`) |",
             f"| Hash | `{meta['sha256']}` |", f"| Owner | {meta.get('owner') or env.cfg.get(f'governance.owners.{kind}')} |",
             f"| Status | {head['status']} |", f"| Built on data as of | {meta.get('as_of', '-')} |", "",
             "## Purpose", "", PURPOSE[kind], "",
             "## Data used", "",
             f"- Train window: {' to '.join(meta.get('train_window', [])) or 'none (not trained: settings only)'}",
             f"- Tuning window: {' to '.join(meta.get('threshold_window') or meta.get('tuning_window') or []) or 'see method'}",
             f"- Dataset file hashes: {', '.join(f'{k} {v[:12]}' for k, v in sorted(meta.get('data_file_hashes', {}).items()))}",
             "", "## Method", "", METHOD[kind], "",
             "## Settings", "", "```yaml", yaml.safe_dump(settings, sort_keys=False).strip() or "{}", "```"]
    if meta.get("threshold") is not None:
        lines += ["", f"Threshold: {meta['threshold']:.4f}"]
    if meta.get("cutoff") is not None:
        lines += ["", f"Queue cut-off: {meta['cutoff']:.4f}; chosen settings: {meta.get('chosen')}"]
    if meta.get("uses_models"):
        lines += ["", "Uses: " + ", ".join(f"{k} {x['name']}" for k, x in meta["uses_models"].items())]
    lines += ["", "## Test results", ""]
    if v:
        lines += [f"Validation on the held-out test window: **{v['verdict'].upper()}** "
                  f"(report: `validation/{meta['name']}.md`).", "", "| Check | Value | Pass mark | Result |",
                  "| --- | ---: | ---: | --- |"]
        for c in v["checks"]:
            lines.append(f"| {c['name']} | {_fmt(c['value'])} | {c['rule']} | {'pass' if c['passed'] else 'FAIL'} |")
    else:
        lines.append("Not validated yet: run `amlengine models validate " + kind + "`.")
    lines += ["", "## Known limits", ""] + [f"- {x}" for x in LIMITS[kind]]
    lines += ["", "## Sign-off", "",
              "The model owner reads this card and the validation report, then sets `status: approved`, "
              "`approved_by` and `approved_on` in the header above. Runs refuse a version whose card isn't "
              "approved, whose validation didn't pass, or whose hash doesn't match the model file. A new version "
              "never replaces an approved one until it is approved itself."]
    path.write_text("\n".join(lines) + "\n")
    return path


def _fmt(v):
    if v is None:
        return "-"
    return f"{v:.3f}" if isinstance(v, float) else str(v)


# ---------------------------------------------------------------- validation
def validate(kind: str, env: Env, meta: dict | None = None) -> dict:
    """Re-run a version on the held-out test window, check the agreed pass marks, compare with the previous version."""
    from .measure import evaluate_flags
    from ..baseline import transactions_in
    meta = meta or latest(env.models_dir, kind)
    if meta is None:
        raise NotApproved(f"no {kind} model to validate")
    marks = env.cfg.get(f"governance.validation.{kind}")
    lo, hi = env.truth.window("test")
    n_tx = transactions_in(env.ds, env.truth, "test")
    checks, measures = [], {}
    if kind == "ranking":
        from .pipeline import run_with_versions
        uses = {k: _version(env, k, x["name"]) for k, x in meta["uses_models"].items()}
        out = run_with_versions(env, {**uses, "ranking": meta}, run_dir=None)
        t, b = out["eval"]["results"]["test"]["measure"], out["eval"]["baseline"]["test"]["measure"]
        ratio = t["recall"] / b["recall"] if b["recall"] else None
        red = 1 - t["alerts_per_1000"] / b["alerts_per_1000"] if b["alerts_per_1000"] else None
        measures = {"recall": t["recall"], "alerts_per_1000": t["alerts_per_1000"], "alert_reduction": red,
                    "ml_only_recall": t["ml_only_recall"]}
        checks += [_check("recall against rules alone", ratio, f">= {marks['min_recall_vs_baseline']}",
                          ratio is not None and ratio >= marks["min_recall_vs_baseline"] - 1e-9),
                   _check("alert reduction against rules alone", red, f">= {marks['min_alert_reduction']}",
                          red is not None and red >= marks["min_alert_reduction"] - 1e-9)]
    else:
        flags = flags_for(kind, env, meta, lo, hi)
        ev = evaluate_flags(flags, env.truth, "test", n_tx)
        m = ev["measure"]
        measures = {"recall": m["recall"], "precision": m["precision"], "alerts_per_1000": m["alerts_per_1000"]}
        if kind == "anomaly":
            checks += [_check("precision", m["precision"], f">= {marks['min_precision']}",
                              (m["precision"] or 0) >= marks["min_precision"]),
                       _check("alerts per 1,000 transactions", m["alerts_per_1000"],
                              f"<= {marks['max_alerts_per_1000']}", m["alerts_per_1000"] <= marks["max_alerts_per_1000"])]
        elif kind == "network":
            pos = env.truth.suspicious_customers("test", ["mule_ring", "circular_flow"])
            got = {f.customer_id for f in flags}
            rr = len(pos & got) / len(pos) if pos else None
            dec = sum(v["flagged"] for v in ev["decoys_by_type"].values())
            measures.update({"ring_recall": rr, "decoys_flagged": dec})
            checks += [_check("recall on mule rings and circular flows", rr, f">= {marks['min_ring_recall']}",
                              rr is not None and rr >= marks["min_ring_recall"]),
                       _check("decoys flagged", dec, f"<= {marks['max_decoys_flagged']}", dec <= marks["max_decoys_flagged"])]
        elif kind == "names":
            want = {(lb["entity"], lb["record_ids"]) for lb in env.truth.labels_where(
                typologies=["sanctions_name_variant"], split="test")}
            got = {(f.entity, f.record_id) for f in flags}
            vr = len(want & got) / len(want) if want else None
            ns = sum(v["flagged"] for k, v in ev["decoys_by_type"].items() if k == "decoy_namesake")
            measures.update({"variant_recall": vr, "namesakes_flagged": ns})
            checks += [_check("recall on sanctions name variants", vr, f">= {marks['min_variant_recall']}",
                              vr is not None and vr >= marks["min_variant_recall"])]
    prev = _previous(env, kind, meta)
    if prev:
        drop = env.cfg.get("governance.validation.max_drop_vs_previous")
        key = {"anomaly": "precision", "network": "ring_recall", "names": "variant_recall", "ranking": "recall"}[kind]
        a, b = measures.get(key), prev["measures"].get(key)
        if a is not None and b is not None:
            checks.append(_check(f"{key} against {prev['model']}", a - b, f">= -{drop}", a - b >= -drop - 1e-9))
    verdict = "passed" if all(c["passed"] for c in checks) else "failed"
    report = {"model": meta["name"], "kind": kind, "sha256": meta["sha256"], "window": [lo.isoformat(), hi.isoformat()],
              "measures": measures, "checks": checks, "verdict": verdict, "previous": prev["model"] if prev else None,
              "validated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    vdir = env.cards_dir / "validation"
    vdir.mkdir(parents=True, exist_ok=True)
    (vdir / f"{meta['name']}.json").write_text(json.dumps(report, indent=2, default=str) + "\n")
    (vdir / f"{meta['name']}.md").write_text(render_validation(report))
    write_card(env, meta, report)
    if env.audit:
        AuditLog(env.audit).record("ml_model_validated", getpass.getuser(), {
            "model": meta["name"], "sha256": meta["sha256"], "verdict": verdict, "measures": measures})
    return report


def _check(name, value, rule, passed) -> dict:
    return {"name": name, "value": value, "rule": rule, "passed": bool(passed)}


def _version(env: Env, kind: str, name: str) -> dict:
    for m in list_models(env.models_dir, kind):
        if m["name"] == name:
            return m
    raise NotApproved(f"{name} is not in {env.models_dir}")


def _previous(env: Env, kind: str, meta: dict) -> dict | None:
    for m in reversed(list_models(env.models_dir, kind)):
        if m["version"] < meta["version"]:
            p = env.cards_dir / "validation" / f"{m['name']}.json"
            if p.exists():
                return json.loads(p.read_text())
    return None


def render_validation(r: dict) -> str:
    out = [f"# Validation: {r['model']}", "", f"Held-out test window {r['window'][0]} to {r['window'][1]}. "
           f"Verdict: **{r['verdict'].upper()}**." + (f" Compared with {r['previous']}." if r["previous"] else
                                                       " No earlier version to compare with."), "",
           "| Check | Value | Pass mark | Result |", "| --- | ---: | ---: | --- |"]
    for c in r["checks"]:
        out.append(f"| {c['name']} | {_fmt(c['value'])} | {c['rule']} | {'pass' if c['passed'] else 'FAIL'} |")
    out += ["", "Measures: " + ", ".join(f"{k} {_fmt(v)}" for k, v in r["measures"].items())]
    return "\n".join(out) + "\n"


def flags_for(kind: str, env: Env, meta: dict, lo=None, hi=None) -> list:
    """Flags from one specific version of anomaly, network or names, between lo and hi (whole history if None)."""
    from . import anomaly, names, network
    obj = load_model(env.models_dir, meta)
    as_of = env.truth.as_of
    lo = lo or env.truth.window("train")[0]
    hi = hi or env.truth.window("test")[1]
    if kind == "anomaly":
        _, fl, _ = anomaly.run(env.ds, env.profile, env.cfg, as_of, model=obj, split=None)
        fl = [f for f in fl if lo <= f.date <= hi]
    elif kind == "network":
        cfg = with_section(env.cfg, "network", obj["config"])
        fl = network.to_flags(network.detect(env.ds, cfg), meta["name"], obj["config"]["score"]["min_score"], lo, hi)
    elif kind == "names":
        cfg = with_section(env.cfg, "names", obj["config"])
        fl = names.to_flags(names.score_all(env.ds, cfg, as_of), obj["threshold"], meta["name"], lo, hi)
    else:
        raise ValueError(kind)
    for f in fl:
        f.model = meta["name"]
    return fl


# ---------------------------------------------------------------- drift
def psi(expected: np.ndarray, actual: np.ndarray, bins: int = 10) -> float:
    """Population stability index of `actual` against `expected`, on the expected distribution's quantile bins."""
    expected, actual = np.asarray(expected, float), np.asarray(actual, float)
    expected, actual = expected[~np.isnan(expected)], actual[~np.isnan(actual)]
    if not len(expected) or not len(actual):
        return float("nan")
    edges = np.unique(np.quantile(expected, np.linspace(0, 1, bins + 1)))
    if len(edges) < 2:
        edges = np.array([expected.min(), expected.min() + 1e-9])
    inner = edges[1:-1]
    e = np.bincount(np.searchsorted(inner, expected, side="right"), minlength=len(edges) - 1) / len(expected)
    a = np.bincount(np.searchsorted(inner, actual, side="right"), minlength=len(edges) - 1) / len(actual)
    e, a = np.clip(e, 1e-4, None), np.clip(a, 1e-4, None)
    return float(np.sum((a - e) * np.log(a / e)))


def drift(env: Env, latest_split: str = "test") -> dict:
    from .anomaly import customer_features
    d = env.cfg.get("governance.drift")
    f = customer_features(env.ds, env.profile, env.truth.as_of)
    tl, th = env.truth.window("train")
    ll, lh = env.truth.window(latest_split)
    # Only days whose windows are full: in the first weeks of history the 30-day totals and z-scores are still
    # filling up, which would look like drift that isn't there.
    full_from = tl + timedelta(days=d.get("warm_up_days", 35))
    train, last = f[(f["date"] >= full_from) & (f["date"] <= th)], f[(f["date"] >= ll) & (f["date"] <= lh)]
    feats = [{"feature": x, "psi": round(psi(train[x], last[x], d["bins"]), 4)} for x in d["features"]]
    for r in feats:
        r["review_needed"] = bool(r["psi"] > d["psi_review"])
    days = lambda lo, hi: (hi - lo).days + 1
    count = lambda lo, hi: sum(1 for a in env.ds.tables["alerts"] if lo <= a["created_date"] <= hi
                               and env.truth.alert_truth.get(a["alert_id"], {}).get("control_test") != "true")
    per_day = {"train": count(tl, th) / days(tl, th), latest_split: count(ll, lh) / days(ll, lh)}
    change = per_day[latest_split] / per_day["train"] - 1 if per_day["train"] else None
    volume_review = change is not None and abs(change) > d["alert_volume_change_review"]
    status = "review needed" if volume_review or any(r["review_needed"] for r in feats) else "stable"
    out = {"status": status, "compared": {"train": [full_from.isoformat(), th.isoformat()],
                                          latest_split: [ll.isoformat(), lh.isoformat()]},
           "features": feats, "alerts_per_day": per_day, "alert_volume_change": change,
           "alert_volume_review_needed": volume_review, "thresholds": d}
    if env.audit:
        AuditLog(env.audit).record("drift_check", getpass.getuser(), {"status": status,
                                                                     "psi": {r["feature"]: r["psi"] for r in feats},
                                                                     "alert_volume_change": change})
    return out


def render_drift(r: dict) -> str:
    out = [f"# Drift check: {r['status'].upper()}", "",
           f"Training window {r['compared']['train'][0]} to {r['compared']['train'][1]} against the latest window "
           f"{list(r['compared'].values())[1][0]} to {list(r['compared'].values())[1][1]}.", "",
           "| Feature | PSI | |", "| --- | ---: | --- |"]
    for f in r["features"]:
        out.append(f"| {f['feature']} | {f['psi']:.3f} | {'review needed' if f['review_needed'] else 'stable'} |")
    ch = r["alert_volume_change"]
    out += ["", f"Alerts per day: {', '.join(f'{k} {v:.1f}' for k, v in r['alerts_per_day'].items())} "
            f"({'-' if ch is None else f'{ch:+.0%}'}; {'review needed' if r['alert_volume_review_needed'] else 'stable'}).",
            "", f"PSI above {r['thresholds']['psi_review']} or an alert volume change above "
            f"{r['thresholds']['alert_volume_change_review']:.0%} means a person should review the models."]
    return "\n".join(out) + "\n"
