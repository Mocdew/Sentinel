"""The Streamlit screens. Start with `amlengine dashboard serve`.

Every button calls a function in services.py, which checks the role and logs the
action; this file only lays things out.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

from amlengine.dashboard import connectors, db, services as sv
from amlengine.dashboard.settings import DEFAULT_DASHBOARD, Settings


@st.cache_resource
def _engine(url: str):
    return db.connect(url)


@st.cache_resource
def _connector(name: str, data_dir: str, schema: str):
    con = connectors.make(name, Path(data_dir), Path(schema))
    return con if con.available() else None


def settings() -> Settings:
    if "settings" in st.session_state:
        return st.session_state["settings"]
    cfg = Path(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].endswith(".yaml") else DEFAULT_DASHBOARD
    return Settings.load(cfg)


def _say(fn, *a, **kw):
    """Run a service call; show refusals and errors as messages, not tracebacks."""
    try:
        return fn(*a, **kw)
    except sv.AccessDenied as e:
        st.error(f"Not allowed: {e}")
    except (sv.ActionError, ValueError) as e:
        st.warning(str(e))
    return None


def _table(rows, cols=None):
    if rows:
        df = pd.DataFrame(rows)
        st.dataframe(df[cols] if cols else df, hide_index=True, width="stretch")
    else:
        st.caption("Nothing to show.")


# ------------------------------------------------------------------ analyst
def page_analyst(s, eng, con, user):
    st.header("Alert queue")
    runs = sv.queue_runs(eng)
    if not runs:
        st.info("No run with a ranked queue yet. Run `amlengine assess --ml ...`, then `amlengine dashboard load`.")
        return
    labels = {r["run_id"]: f"{r['run_id']} (data as of {r['as_of']}{', test run' if r['includes_drafts'] else ''})"
              for r in runs}
    run_id = st.selectbox("Run", list(labels), format_func=labels.get, key="q_run")
    c1, c2 = st.columns(2)
    above = c1.toggle("Only items above the review cut-off", value=True, key="q_above")
    decided = c2.toggle("Show decided items", value=False, key="q_decided")
    rows = _say(sv.queue, eng, s, user, run_id, only_above_cutoff=above, include_decided=decided) or []
    st.caption(f"{len(rows)} item(s). Ordered by the ranking model; every score is shown with its reasons.")
    _table([{"Rank": r["rank"], "Customer": r["customer_id"], "Source": r["source"], "Day": r["day"],
             "Likelihood": round(r["probability"], 3), "Status": r["status"],
             "Top reason": (r["reasons"] or ["-"])[0]} for r in rows])
    if not rows:
        return
    pick = st.selectbox("Open an item", [r["item_id"] for r in rows],
                        format_func=lambda i: next(f"#{r['rank']} {r['customer_id']} {r['source']} {r['day']}"
                                                   for r in rows if r["item_id"] == i), key="q_item")
    d = _say(sv.item_detail, eng, s, user, con, run_id, pick)
    if not d:
        return
    it = d["item"]
    st.subheader(f"{it['customer_id']}: {it['source']} on {it['day']}")
    st.markdown("**Why it is here**")
    for r in it["reasons"] or []:
        st.markdown(f"- {r}")
    if d["findings"]:
        st.markdown("**Rule findings on this customer in this run**")
        _table([{"Policy": f["policy_id"], "Type": f["finding_type"], "Severity": f["severity"],
                 "Message": f["message"], "Reasons": "; ".join(f["reasons"] or [])} for f in d["findings"]])
    if d["flags"]:
        st.markdown("**ML flags on this customer**")
        _table([{"Model": f["model"], "Score": round(f["score"], 3), "Day": f["date"],
                 "Reasons": "; ".join(f["reasons"] or [])} for f in d["flags"]])
    if d["customer_visible"]:
        c = d["customer"]
        if c:
            st.markdown("**Customer profile**")
            keep = ["customer_id", "full_name", "customer_type", "country", "risk_rating", "is_pep", "onboarded_date",
                    "last_kyc_review_date", "edd_completed_date", "status"]
            st.dataframe(pd.DataFrame([{k: c.get(k) for k in keep if k in c}]), hide_index=True)
        if d["alerts"]:
            st.markdown("**Alerts behind this item**")
            _table(d["alerts"], ["alert_id", "created_date", "scenario", "decision"])
        st.markdown("**Accounts**")
        _table(d["accounts"], ["account_id", "product", "opened_date", "status"])
        st.markdown("**Recent transactions**")
        _table(d["transactions"], ["transaction_id", "timestamp", "type", "amount", "currency", "counterparty_name",
                                   "counterparty_country"] if d["transactions"] else None)
    if d["history"]:
        st.markdown("**Decisions and notes so far**")
        _table([{"When": h["ts"], "Who": h["actor"], "Action": h["action"], "Note": h["note"]} for h in d["history"]])
    if sv.can(s, user, "queue.decide"):
        st.markdown("**Decide**")
        note = st.text_area("Note (needed to escalate)", key="q_note")
        b1, b2, b3, b4 = st.columns(4)
        for col, action, label in ((b1, "true_positive", "True positive"), (b2, "false_positive", "False positive"),
                                   (b3, "escalate", "Escalate"), (b4, "note", "Add note")):
            if col.button(label, key=f"qb_{action}"):
                msg = _say(sv.act_on_item, eng, s, user, con, run_id, pick, action, note)
                if msg:
                    st.success(msg)


# ------------------------------------------------------------------ officer
def _val(v):
    import json
    return v if isinstance(v, str) else json.dumps(v, ensure_ascii=False, default=str)


def page_officer(s, eng, con, user):
    st.header("Proposed changes")
    st.caption("Drafted by the regulatory watcher. Nothing is live until you approve it; approval makes a new version.")
    show_all = st.toggle("Show decided proposals", value=False, key="p_all")
    rows = _say(sv.proposals, s, user, include_decided=show_all) or []
    _table([{"ID": p["id"], "Status": p["status"], "Summary": p["summary"], "Source": p["source"]["title"],
             "Policies": ", ".join(p["affected_policies"])} for p in rows])
    if not rows:
        return
    pid = st.selectbox("Open a proposal", [p["id"] for p in rows], key="p_pick")
    p = _say(sv.proposal, s, user, pid)
    if not p:
        return
    st.subheader(f"{p['id']}: {p['summary']}")
    c1, c2 = st.columns(2)
    c1.markdown("**Old value**")
    c1.code(_val(p["old_value"]))
    c2.markdown("**New value**")
    c2.code(_val(p["new_value"]))
    st.markdown("**Source text**")
    st.info(p["change"]["evidence"])
    st.markdown(f"Source: [{p['source']['title']}]({p['source']['url']}), fetched {p['source']['fetched_at']}, "
                f"saved copy `{p['source']['snapshot_sha256'][:16]}...`")
    t = p["target"]
    st.markdown(f"Would change: **{t['type'].replace('_', ' ')}** `{t['name'] or 'new draft policy'}` "
                f"({t['op']}{' ' + t['item'] if t.get('item') else ''}). "
                f"Affected policies: {', '.join(p['affected_policies']) or 'none'}.")
    if p["status"] != "pending":
        d = p["decision"]
        st.markdown(f"Decision: **{p['status']}** by {d['by']} on {d['on']}: {d['note']}")
        return
    if sv.can(s, user, "proposals.decide"):
        note = st.text_area("Reason for your decision (kept on record)", key="p_note")
        b1, b2 = st.columns(2)
        for col, ok, label in ((b1, True, "Approve"), (b2, False, "Reject")):
            if col.button(label, key=f"pb_{'approve' if ok else 'reject'}"):
                msg = _say(sv.decide_proposal, eng, s, user, pid, ok, note)
                if msg:
                    st.success(msg)


# ------------------------------------------------------------------ auditor
def page_auditor(s, eng, con, user):
    st.header("Compliance and audit trail")
    st.caption("Read-only. Scores are the share of applicable records that passed each control check; "
               "insufficient evidence counts as not passed. Detection policies have no score: they raise red flags.")
    runs = _say(sv.runs_list, eng, s, user) or []
    if not runs:
        st.info("No runs loaded yet. Run `amlengine dashboard load`.")
        return
    labels = {r["run_id"]: f"{r['run_id']} (as of {r['as_of']}, profile v{r['profile_version']}"
                           f"{', test run on draft policies' if r['includes_drafts'] else ''})" for r in runs}
    run_id = st.selectbox("Run", list(labels), format_func=labels.get, key="a_run")
    t1, t2, t3, t4 = st.tabs(["By policy", "By FATF Recommendation", "Trend", "Audit trail"])
    with t1:
        rows = sv.compliance_by_policy(eng, s, user, run_id)
        _table([{"Policy": p["policy"], "Kind": p["kind"], "FATF": ", ".join(p["fatf"]),
                 "Score %": p["score"],
                 "Applicable": p["applicable"], "Passed": p["passed"], "Failed": p["failed"],
                 "Insufficient evidence": p["insufficient"]} for p in rows])
    with t2:
        _table([{"Recommendation": r["recommendation"], "Score %": r["score"], "Applicable": r["applicable"],
                 "Passed": r["passed"], "Policies": r["policies"]} for r in sv.compliance_by_fatf(eng, s, user, run_id)])
    with t3:
        tr = sv.trend(eng, s, user)
        if tr:
            df = pd.DataFrame(tr).set_index("generated_at")
            st.line_chart(df[["control_pass_rate"]], y_label="Control pass rate %")
            _table(tr, ["run_id", "as_of", "control_pass_rate", "breaches", "red_flags", "test_run",
                        "profile_version", "data_current"])
            st.caption("Runs on earlier datasets are included; data_current shows which used today's data.")
    with t4:
        if sv.can(s, user, "audit.view"):
            ev = st.selectbox("Event", [""] + (sv.audit_trail(s, user)["events"] or []), key="a_event")
            trail = sv.audit_trail(s, user, event=ev or None, connector=con)
            (st.success if trail["intact"] else st.error)(
                ("Audit chain intact: " if trail["intact"] else "AUDIT LOG ALTERED: ") + trail["explanation"])
            _table([{"When": r["ts"], "Event": r["event"], "Who": r["actor"],
                     "Details": str(r["details"])[:200]} for r in trail["rows"]])
    if sv.can(s, user, "evidence.export") and st.button("Export evidence for this run", key="a_export"):
        path = _say(sv.export_evidence, eng, s, user, run_id)
        if path:
            st.success(f"Evidence pack written: {path.name}")
            st.download_button("Download", path.read_bytes(), file_name=path.name, mime="application/zip",
                               key="a_download")


# ------------------------------------------------------------------ data scientist
def page_models(s, eng, con, user):
    st.header("Models")
    st.caption("A model is used only once its card is approved, its validation passed and its file hash matches. "
               "Retraining makes a new candidate; the approved version stays in use.")
    rows = _say(sv.model_status, s, user) or []
    _table([{"Model": m["name"], "Approved": "yes" if m["approved"] else "no", "Validation": m["validation"],
             "Why not usable": "; ".join(m["problems"]) or "-", "Hash": m["sha256"][:12]} for m in rows])
    if rows:
        pick = st.selectbox("Validation detail", [m["name"] for m in rows], key="m_pick")
        m = next(x for x in rows if x["name"] == pick)
        _table([{"Check": c["name"], "Value": c["value"], "Rule": c["rule"], "Passed": c["passed"]}
                for c in m["checks"]])
    fb = sv.feedback_volume(s, user)
    st.subheader("Analyst feedback")
    st.markdown(f"{fb['total']} decision(s) recorded" + (f", latest {fb['latest']}" if fb["latest"] else "") +
                (": " + ", ".join(f"{k} {v}" for k, v in fb["by_decision"].items()) if fb["by_decision"] else "."))
    if fb["by_day"]:
        st.bar_chart(pd.Series(fb["by_day"], name="decisions"))
    st.subheader("Drift")
    if st.button("Run a drift check", key="m_drift"):
        r = _say(sv.drift_check, eng, s, user)
        if r:
            (st.warning if r["status"] != "stable" else st.success)(f"Drift check: {r['status']}")
            st.markdown(r["text"])
    if sv.can(s, user, "models.retrain"):
        st.subheader("Retrain")
        kind = st.selectbox("Model", ["anomaly", "network", "names", "ranking"], key="m_kind")
        if st.button("Build a new candidate and validate it", key="m_retrain"):
            with st.spinner("Training and validating..."):
                r = _say(sv.retrain, eng, s, user, kind)
            if r:
                st.success(f"Built {r['name']}: validation {r['validation']}. Its card ({r['card']}) needs the "
                           "model owner's approval before it is used.")
                st.markdown(r["text"])


PAGES = {"queue.view": ("Alert queue", page_analyst),
         "models.view": ("Models", page_models),
         "compliance.view": ("Compliance and audit", page_auditor),
         "proposals.view": ("Proposed changes", page_officer)}


def main():
    st.set_page_config(page_title="Sentinel", layout="wide")
    s = settings()
    eng = _engine(s.database_url)
    con = _connector(s.evidence_connector, str(s.data_dir), str(s.schema_path))
    user = current_user(s)
    if user is None:
        return
    pages = [(title, fn) for perm, (title, fn) in PAGES.items() if sv.can(s, user, perm)]
    st.sidebar.markdown(f"**{user.name}**  \n{s.roles[user.role]['title']}")
    if not pages:
        st.warning("Your role has no screens.")
        return
    title = st.sidebar.radio("Screen", [t for t, _ in pages], key="page")
    dict(pages)[title](s, eng, con, user)


def current_user(s):
    """The signed-in user, or a sign-in form. Signs out after `session_minutes` without activity."""
    import time
    from amlengine.dashboard import access
    if s.extra.get("test_mode") and "test_user" in st.session_state:  # tests only: settings injected by test code
        return st.session_state["test_user"]
    user, now = st.session_state.get("user"), time.time()
    limit = 60 * float(s.extra.get("session_minutes", 30))
    if user and now - st.session_state.get("last_seen", 0) > limit:
        st.session_state.pop("user", None)
        user = None
        st.info("You were signed out after a period without activity.")
    if user:
        st.session_state["last_seen"] = now
        if st.sidebar.button("Sign out", key="sign_out"):
            st.session_state.pop("user", None)
            st.rerun()
        return user
    st.title("Sentinel")
    st.caption("AML policy compliance. Sign in with the name and password your administrator set up.")
    if not access.load_users(s.users_file):
        st.warning("No users are set up yet. On the server run: amlengine dashboard users add NAME ROLE")
        return None
    with st.form("sign_in"):
        name = st.text_input("Name", key="si_name")
        pw = st.text_input("Password", type="password", key="si_password")
        go = st.form_submit_button("Sign in")
    if go:
        u = access.authenticate(s, name, pw)
        if u:
            st.session_state["user"], st.session_state["last_seen"] = u, now
            st.rerun()
        st.error("Name or password not recognised.")
    return None


if __name__ == "__main__":
    main()
