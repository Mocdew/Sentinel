"""Gate 6: the web screens' API does each role's job, and only its job, through the same service layer.

Runs in a temporary folder on Gate 5's generated world (four roles plus a test reviewer role that may read
the queue but not see personal data), driven through the API with real sign-ins and cookies.

  1. every route refuses every role without its permission (403) and refuses no session (401); every route
     the app has is in this gate's table, so a new route cannot skip it
  2. personal data is masked through the API (queue list, item detail, audit trail) for roles without it
  3. each write adds exactly one action row and one audit entry; sign-in, sign-out and each session ending
     add one audit entry; the chain stays intact
  4. a write without the X-Sentinel header is refused; an expired session is refused
  5. the lockout holds after 5 bad passwords through the API
  6. the same action through the service layer and through the API leaves the same rows (both paths end in
     one service function; until step 6.7 the other path was the Streamlit screen)
  7. the screens build (`npm run build`) and the API serves them with its security headers
  8. Gate 5 still passes

The browser smoke test in the spec's check 7 (each role signs in, does its main action, sees it after a
reload) is done by hand in a browser; this gate covers everything below the screen.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

from sqlalchemy import func, select, update

from ..audit import AuditLog
from ..config import DEFAULT_POLICIES, ROOT
from ..dashboard import access, connectors, db, services as sv
from ..dashboard.demo import build_world
from ..dashboard.gate import PW, USERS
from ..dashboard.settings import DEFAULT_DASHBOARD
from . import session
from .app import create_app

H = {"X-Sentinel": "1"}
WEB = ROOT / "web"

# The separation of duties the screens are built on. Fixed here on purpose: a role given more than this in
# the config fails the gate, as it does Gate 5.
ROLE_CAN = {
    "analyst": {"queue.view", "queue.decide", "customer.view"},
    "officer": {"proposals.view", "proposals.decide"},
    "auditor": {"compliance.view", "audit.view", "evidence.export"},
    "data_scientist": {"models.view", "models.retrain"},
}
REVIEWER = ("Gate Reviewer", "reviewer")      # reads the queue, sees no personal data: exercises the masking

# Every route the app serves, with the permission it needs. None: signed in is enough.
ROUTES = [
    ("GET", "/api/meta", None, None),
    ("GET", "/api/queue/runs", "queue.view", None),
    ("GET", "/api/queue/{run}", "queue.view", None),
    ("GET", "/api/queue/{run}/{item}", "queue.view", None),
    ("POST", "/api/queue/{run}/{item}/actions", "queue.decide", {"action": "note", "note": "gate"}),
    ("GET", "/api/proposals", "proposals.view", None),
    ("GET", "/api/proposals/{pid}", "proposals.view", None),
    ("POST", "/api/proposals/{pid}/decision", "proposals.decide", {"approve": False, "note": "gate"}),
    ("GET", "/api/runs", "compliance.view", None),
    ("GET", "/api/runs/{run}/policies", "compliance.view", None),
    ("GET", "/api/runs/{run}/fatf", "compliance.view", None),
    ("GET", "/api/trend", "compliance.view", None),
    ("GET", "/api/audit", "audit.view", None),
    ("POST", "/api/runs/{run}/evidence", "evidence.export", None),
    ("GET", "/api/models", "models.view", None),
    ("GET", "/api/models/feedback", "models.view", None),
    ("POST", "/api/models/drift", "models.view", None),
    ("POST", "/api/models/{kind}/retrain", "models.retrain", None),
]
PUBLIC = {("GET", "/api/public"), ("POST", "/api/session"), ("GET", "/api/session"), ("DELETE", "/api/session")}


def _app_routes(app) -> set[tuple[str, str]]:
    out = set()
    for r in app.routes:
        path = getattr(r, "path", "")
        if path.startswith("/api/"):
            for m in getattr(r, "methods", None) or ():
                if m != "HEAD":
                    out.add((m, re.sub(r"\{[^}]+\}", "{}", path)))
    return out


def _template(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{}", path)


def _audit(s) -> list[dict]:
    return [json.loads(x) for x in s.audit_path.read_text().splitlines() if x.strip()] if s.audit_path.exists() else []


def _n_actions(eng) -> int:
    with eng.connect() as cx:
        return cx.execute(select(func.count()).select_from(db.actions)).scalar_one()


def _last_actions(eng, n: int) -> list[dict]:
    with eng.connect() as cx:
        rows = cx.execute(select(db.actions).order_by(db.actions.c.id.desc()).limit(n)).mappings()
        return [dict(r) for r in rows][::-1]


def run_gate6(*, work: Path | None = None, dashboard_config: Path = DEFAULT_DASHBOARD, web_dir: Path = WEB,
              build: bool = True, include_gate5: bool = True) -> dict:
    from fastapi.testclient import TestClient
    from ..watcher.fetch import OfflineFetcher
    from ..watcher.run import run_watch
    tmp = Path(work) if work else Path(tempfile.mkdtemp(prefix="gate6-"))
    s = build_world(tmp / "world")
    s.roles = {**s.roles, REVIEWER[1]: {"title": "Reviewer (gate test role)",
                                        "can": ["queue.view", "customer.view", "audit.view"],
                                        "sees_personal_data": False}}
    eng = db.connect(s.database_url)
    con = connectors.make("file_export", s.data_dir, s.schema_path)
    db.load_runs(eng, s.reports_dir, con)
    for role, name in USERS.items():
        access.add_user(s, name, role, PW, "gate6")
    access.add_user(s, REVIEWER[0], REVIEWER[1], PW, "gate6")
    run_watch(sv._watch_cfg(s), OfflineFetcher(ROOT / "tests" / "fixtures" / "watcher" / "v1"),
              profile_path=s.profile_path, policies_dir=DEFAULT_POLICIES, audit_path=s.audit_path, mode="gate6",
              actor="watcher")
    app = create_app(s)
    checks: list[dict] = []

    def check(name, ok, detail=""):
        checks.append({"check": name, "passed": bool(ok), "detail": detail})

    def client(name=None):
        c = TestClient(app, base_url="http://localhost")
        if name:
            r = c.post("/api/session", json={"name": name, "password": PW}, headers=H)
            if r.status_code != 200:
                raise RuntimeError(f"{name} could not sign in: {r.status_code} {r.text}")
        return c

    analyst = sv.User(USERS["analyst"], "analyst")
    every = sv.queue(eng, s, analyst, "run-test", only_above_cutoff=False, include_decided=True)
    item_ids = [r["item_id"] for r in every]
    values = {"run": "run-test", "item": quote(item_ids[-1], safe=""), "pid": "WP-0003", "kind": "network"}

    def url(path):
        return path.format(**values)

    writes: list[tuple[str, bool, str]] = []      # (what, exactly one row and one audit entry, detail)

    def write(label, c, path, body=None):
        rows, audit = _n_actions(eng), sum(e["event"] == "dashboard_action" for e in _audit(s))
        r = c.post(path, json=body, headers=H)
        new_rows = _n_actions(eng) - rows
        new_audit = sum(e["event"] == "dashboard_action" for e in _audit(s)) - audit
        writes.append((label, r.status_code == 200 and new_rows == 1 and new_audit == 1,
                       f"{label}: HTTP {r.status_code}, {new_rows} rows, {new_audit} audit entries"))
        return r

    # 1. every route, every role
    missing = _app_routes(app) - {(m, _template(p)) for m, p, _, _ in ROUTES} - {(m, _template(p)) for m, p in PUBLIC}
    check("Every API route is in the gate's permission table", not missing,
          ", ".join(f"{m} {p}" for m, p in sorted(missing)))
    anon = client()
    unguarded = [f"{m} {p}" for m, p, _, body in ROUTES
                 if anon.request(m, url(p), json=body, headers=H).status_code != 401]
    check("Every route refuses a request with no session (401)", not unguarded, ", ".join(unguarded))
    rows_before = _n_actions(eng)
    wrong = []
    for role, name in USERS.items():
        c = client(name)
        for m, p, perm, body in ROUTES:
            allowed = perm is None or perm in ROLE_CAN[role]
            if not allowed:
                code = c.request(m, url(p), json=body, headers=H).status_code
                if code != 403:
                    wrong.append(f"{role} got {code} on {m} {p}")
            elif m == "GET":
                code = c.get(url(p)).status_code
                if code != 200:
                    wrong.append(f"{role} got {code} on {m} {p}")
    check("Each role is refused (403) every route outside its permissions, and reads its own (200)",
          not wrong and _n_actions(eng) == rows_before, "; ".join(wrong[:6]))

    # 6 (first, while the queue is untouched). The same action through the service layer and through the API
    first = sv.queue(eng, s, analyst, "run-test")[0]["item_id"]
    sv.act_on_item(eng, s, analyst, con, "run-test", first, "true_positive", "")
    via_service = _last_actions(eng, 1)[0]
    audit_service = _audit(s)[-1]
    ac = client(USERS["analyst"])
    open_items = ac.get("/api/queue/run-test").json()
    write("Analyst marks true positive", ac, f"/api/queue/run-test/{quote(open_items[0]['item_id'], safe='')}/actions",
          {"action": "true_positive", "note": ""})
    via_api = _last_actions(eng, 1)[0]
    audit_api = _audit(s)[-1]
    same = (via_service["item_id"] != via_api["item_id"]
            and {k: via_service[k] for k in ("actor", "role", "action", "note")}
            == {k: via_api[k] for k in ("actor", "role", "action", "note")}
            and set(via_service["details"]) == set(via_api["details"])
            and audit_service["event"] == audit_api["event"] == "dashboard_action"
            and set(audit_service["details"]) == set(audit_api["details"]))
    check("The same action through the service layer and through the API leaves the same rows", same,
          f"service {via_service['action']} {sorted(via_service['details'])}; "
          f"api {via_api['action']} {sorted(via_api['details'])}")

    # 3. one row and one audit entry per write
    target = next(r for r in every if r["item_id"] != via_service["item_id"] and r["item_id"] != via_api["item_id"])
    full_name = con.customer(target["customer_id"])["full_name"]
    path = f"/api/queue/run-test/{quote(target['item_id'], safe='')}/actions"
    write("Analyst adds a note", ac, path, {"action": "note", "note": f"Called {full_name} about the transfers"})
    write("Analyst escalates", ac, path, {"action": "escalate", "note": "needs the MLRO"})
    write("Officer decides a proposal", client(USERS["officer"]), "/api/proposals/WP-0001/decision",
          {"approve": True, "note": "checked against the FATF statement"})
    aud = client(USERS["auditor"])
    write("Auditor exports evidence", aud, "/api/runs/run-test/evidence")
    ds = client(USERS["data_scientist"])
    write("Data scientist checks drift", ds, "/api/models/drift")
    write("Data scientist builds a candidate", ds, "/api/models/network/retrain")
    check("Each write adds exactly one action row and one audit entry (7 writes)",
          len(writes) == 7 and all(ok for _, ok, _ in writes), "; ".join(d for _, ok, d in writes if not ok))

    def one_more(event, do, reason=None):
        before = [e for e in _audit(s) if e["event"] == event]
        out = do()
        after = [e for e in _audit(s) if e["event"] == event]
        new = after[len(before):]
        return out, len(new) == 1 and (reason is None or new[0]["details"].get("reason") == reason)

    who = USERS["analyst"]
    c = client()
    _, signed_in = one_more("dashboard_sign_in", lambda: c.post("/api/session", json={"name": who, "password": PW},
                                                                headers=H))
    _, signed_out = one_more("dashboard_sign_out", lambda: c.delete("/api/session", headers=H))
    c = client(who)
    token = c.cookies.get(session.COOKIE)
    old = (datetime.now(timezone.utc) - timedelta(minutes=int(s.extra.get("session_minutes", 30)) + 5)).isoformat()
    with eng.begin() as cx:
        cx.execute(update(db.sessions).where(db.sessions.c.token_sha256 == session._hash(token)).values(last_seen=old))
    expired, ended = one_more("dashboard_session_ended", lambda: c.get("/api/meta"), "expired")
    access.add_user(s, "Gate Leaver", "analyst", PW, "gate6")
    c = client("Gate Leaver")
    access.remove_user(s, "Gate Leaver", "gate6")
    changed, ended_changed = one_more("dashboard_session_ended", lambda: c.get("/api/meta"), "account_changed")
    check("Sign-in, sign-out and each session ending add one audit entry",
          signed_in and signed_out and ended and ended_changed and changed.status_code == 401)

    # 2. personal data through the API
    rv = client(REVIEWER[0])
    masked = access.mask_name(full_name)
    q_analyst = {r["item_id"]: r for r in ac.get("/api/queue/run-test?decided=true&all=true").json()}
    q_reviewer = {r["item_id"]: r for r in rv.get("/api/queue/run-test?decided=true&all=true").json()}
    item_path = f"/api/queue/run-test/{quote(target['item_id'], safe='')}"
    d_analyst = ac.get(item_path).text
    d_reviewer = rv.get(item_path).text
    raw_log = s.audit_path.read_text()
    a_reviewer = rv.get("/api/audit?limit=5000").text
    a_auditor = aud.get("/api/audit?limit=5000").text
    parts = {
        "queue list shows the name to the analyst": q_analyst[target["item_id"]]["customer_name"] == full_name,
        "queue list masks it for the reviewer": q_reviewer[target["item_id"]]["customer_name"] == masked,
        "item detail shows it to the analyst": full_name in d_analyst,
        "item detail masks it for the reviewer (record and notes)": full_name not in d_reviewer and masked in d_reviewer,
        "the audit log holds it": full_name in raw_log,
        "audit trail masks it for the reviewer and auditor": (full_name not in a_reviewer and full_name not in a_auditor
                                                              and masked in a_auditor),
    }
    check("Personal data is masked through the API: queue list, item detail and audit trail", all(parts.values()),
          f"customer {target['customer_id']}" + "".join(f"; failed: {k}" for k, v in parts.items() if not v))

    # 4. the header and expiry
    rows = _n_actions(eng)
    no_header = ac.post(path, json={"action": "note", "note": "forged"})
    check("A write without the X-Sentinel header is refused, and an expired session is refused",
          no_header.status_code == 403 and _n_actions(eng) == rows
          and expired.status_code == 401 and expired.json().get("reason") == "expired")

    # 5. lockout
    access.add_user(s, "Gate Locked", "analyst", PW, "gate6")
    c = client()
    bad = [c.post("/api/session", json={"name": "Gate Locked", "password": "not it"}, headers=H).status_code
           for _ in range(access.LOCKOUT_FAILURES)]
    right = c.post("/api/session", json={"name": "Gate Locked", "password": PW}, headers=H)
    check("The lockout holds after 5 bad passwords through the API",
          bad == [401] * access.LOCKOUT_FAILURES and right.status_code == 401
          and any(e["event"] == "dashboard_sign_in_locked" and e["actor"] == "Gate Locked" for e in _audit(s)))

    intact, n, why = AuditLog(s.audit_path).verify()
    check("Audit chain intact", intact, why or f"{n} entries")

    # 7. the screens
    check(*_screens(web_dir, build, s))

    # 8. Gate 5
    if include_gate5:
        from ..dashboard.gate import run_gate5
        g5 = run_gate5(work=tmp / "gate5", dashboard_config=dashboard_config)
        check("Gate 5 still passes", g5["passed"], f"{sum(c['passed'] for c in g5['checks'])} of {len(g5['checks'])}")
    return {"passed": all(c["passed"] for c in checks), "checks": checks, "work_dir": str(tmp)}


def _screens(web_dir: Path, build: bool, s) -> tuple[str, bool, str]:
    from fastapi.testclient import TestClient
    name = "The screens build and the API serves them with its security headers"
    web_dir = Path(web_dir)
    if build:
        npm = shutil.which("npm")
        if npm is None or not (web_dir / "node_modules").exists():
            return name, False, f"npm or {web_dir / 'node_modules'} missing: run `npm install` in web/"
        r = subprocess.run([npm, "run", "build"], cwd=web_dir, capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            return name, False, "npm run build failed: " + (r.stdout + r.stderr).strip().splitlines()[-1]
    dist = web_dir / "dist"
    if not (dist / "index.html").exists():
        return name, False, f"no {dist / 'index.html'}"
    c = TestClient(create_app(s, dist), base_url="http://localhost")
    page = c.get("/")
    assets = re.findall(r'(?:src|href)="(/assets/[^"]+)"', page.text)
    loaded = [c.get(a).status_code for a in assets]
    api_404 = c.get("/api/no-such-route")
    inline = re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", page.text)    # the page's CSP would refuse these
    ok = (page.status_code == 200 and '<div id="root">' in page.text and assets and loaded == [200] * len(assets)
          and not inline
          and "frame-ancestors 'none'" in page.headers.get("content-security-policy", "")
          and page.headers.get("x-content-type-options") == "nosniff"
          and api_404.status_code == 404 and api_404.json() == {"error": "Not found."})
    return name, ok, (f"{len(assets)} assets" if ok else
                      f"page {page.status_code}, assets {loaded}, {len(inline)} inline scripts, api 404 {api_404.status_code}")


def render_gate6(result: dict) -> str:
    n = sum(c["passed"] for c in result["checks"])
    lines = ["Gate 6: the web screens' API (four roles and a reviewer on a generated test world, real sign-ins)", ""]
    for c in result["checks"]:
        lines.append(f"  {'PASS' if c['passed'] else 'FAIL'}  {c['check']}" + (f"  ({c['detail']})" if c["detail"] else ""))
    lines += ["", f"{n} of {len(result['checks'])} checks passed.",
              "GATE 6 PASSED" if result["passed"] else "GATE 6 FAILED", f"Work folder: {result['work_dir']}",
              "The browser smoke test (each role in the screens, saved after a reload) is done by hand."]
    return "\n".join(lines)
