"""`amlengine api serve`: start the web API (and, later, the built screens)."""
from __future__ import annotations

from ..dashboard.settings import Settings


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
        app = create_app(s)
        print(f"Sentinel API on http://{args.host}:{args.port}/api (Ctrl+C to stop). "
              "In development run the screens with `npm run dev` in web/.")
        uvicorn.run(app, host=args.host, port=args.port, log_level="info", timeout_keep_alive=5)
        return 0
    return 2
