"""`amlengine dashboard ...`: load runs, manage sign-ins, start the screens."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from . import connectors, db
from .settings import Settings


def _connector(s: Settings):
    con = connectors.make(s.evidence_connector, s.data_dir, s.schema_path)
    return con if getattr(con, "available", lambda: True)() else None


def run(args) -> int:
    s = Settings.load(args.config)
    if args.action == "load":
        eng = db.connect(s.database_url)
        con = _connector(s)
        if con is None:
            print(f"No dataset at {s.data_dir}: findings will not be linked to customers.")
        loaded = db.load_runs(eng, s.reports_dir, con)
        print(f"Loaded {len(loaded)} new run(s) into {s.database_url}.")
        for name, n in db.counts(eng).items():
            print(f"  {name:14} {n:>7,} rows")
        return 0
    if args.action == "serve":
        app = Path(__file__).with_name("app.py")
        cmd = [sys.executable, "-m", "streamlit", "run", str(app), "--server.port", str(args.port),
               "--server.address", "localhost", "--server.headless", "true", "--browser.gatherUsageStats", "false", "--", str(args.config)]
        print("Starting the dashboard on http://localhost:%d (local only). Ctrl+C to stop." % args.port)
        return subprocess.call(cmd)
    if args.action == "gate":
        import getpass
        from ..audit import AuditLog
        from .gate import render_gate5, run_gate5
        result = run_gate5(dashboard_config=args.config)
        print(render_gate5(result))
        AuditLog(s.audit_path).record("gate_check", getpass.getuser(), {
            "gate": 5, "passed": result["passed"], "checks": {c["check"]: c["passed"] for c in result["checks"]}})
        return 0 if result["passed"] else 1
    if args.action == "users":
        from .access import users_command
        return users_command(s, args.rest)
    return 2
