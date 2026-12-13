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
        app = create_app(Settings.load(args.config))
        print(f"Sentinel API on http://{args.host}:{args.port}/api (Ctrl+C to stop). "
              "In development run the screens with `npm run dev` in web/.")
        uvicorn.run(app, host=args.host, port=args.port, log_level="info", timeout_keep_alive=5)
        return 0
    return 2
