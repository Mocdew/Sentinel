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
        if s.extra.get("demo_accounts"):
            from ..dashboard.access import seed_demo_accounts
            try:
                added = seed_demo_accounts(s)
            except ValueError as e:
                print(f"Not started: demo account: {e}")
                return 1
            print("Demo sign-ins: " + ", ".join(a["name"] for a in s.extra["demo_accounts"])
                  + (f" (set up: {', '.join(added)})" if added else "") + ". They are listed on the sign-in page.")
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
    if args.action == "bundle":
        from .hosted import make_bundle
        try:
            out = make_bundle(args.out, build_web=not args.skip_build)
        except ValueError as e:
            print(f"Not made: {e}")
            return 1
        print(f"Ready to deploy: {out}\n  cd {out} && npx vercel deploy --prod\n"
              "On Vercel it runs as a demo on a temporary copy: what people do there is lost when the app restarts.")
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
