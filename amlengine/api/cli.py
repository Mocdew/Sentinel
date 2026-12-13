"""`amlengine api serve`: the web API and the built screens. `amlengine api gate`: Gate 6."""
from __future__ import annotations

from ..config import ROOT
from ..dashboard.settings import Settings


WEB_DIST = ROOT / "web" / "dist"


def run(args) -> int:
    if args.action == "serve":
        try:
            import uvicorn
        except ImportError:
            print("The API needs its extras: pip install -e '.[api,dashboard]'")
            return 1
        from .app import create_app
        s = Settings.load(args.config)
        if args.demo:
            from .demo import prepare_demo
            try:
                s = prepare_demo(s, args.demo)
            except ValueError as e:
                print(f"Not started: {e}")
                return 1
            print(f"DEMO MODE on the copy in {args.demo}: proposals are invented Gate 4 fixtures, "
                  "and nothing touches the real database, audit log, data, profile or policies.")
        web = None if args.no_web else WEB_DIST
        app = create_app(s, web)
        if web is not None and (web / "index.html").exists():
            print(f"Sentinel on http://{args.host}:{args.port} (screens and API; Ctrl+C to stop).")
        else:
            print(f"Sentinel API on http://{args.host}:{args.port}/api (Ctrl+C to stop). "
                  + ("" if args.no_web else f"No built screens in {WEB_DIST}: run `npm run build` in web/, ")
                  + "or in development run `npm run dev` there.")
        uvicorn.run(app, host=args.host, port=args.port, log_level="info", timeout_keep_alive=5)
        return 0
    if args.action == "gate":
        import getpass
        from ..audit import AuditLog
        from .gate import render_gate6, run_gate6
        s = Settings.load(args.config)
        result = run_gate6(dashboard_config=args.config, build=not args.skip_build)
        print(render_gate6(result))
        AuditLog(s.audit_path).record("gate_check", getpass.getuser(), {
            "gate": 6, "passed": result["passed"], "checks": {c["check"]: c["passed"] for c in result["checks"]}})
        return 0 if result["passed"] else 1
    return 2
