"""Routes. Start with `amlengine api serve`; in development Vite proxies /api here.

When `web_dir` holds a built frontend (`npm run build` in web/ makes web/dist), the same server serves the
screens at `/`, so one process and one origin carry both.

Errors are `{"error": "<message>"}`: no session → 401, a role without the permission → 403,
something the service refused → 400 (404 when the thing does not exist).
"""
from __future__ import annotations

from functools import cached_property
from pathlib import Path

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from ..dashboard import access, connectors, db
from ..dashboard import services as sv
from ..dashboard.settings import Settings
from . import session

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
CSRF_HEADER = "x-sentinel"


class ApiError(Exception):
    def __init__(self, status: int, message: str, **extra):
        self.status, self.message, self.extra = status, message, extra


class Context:
    """Settings, database and evidence connector, shared by every request."""

    def __init__(self, s: Settings):
        self.s = s
        self.engine = db.connect(s.database_url)

    @cached_property
    def connector(self):
        con = connectors.make(self.s.evidence_connector, self.s.data_dir, self.s.schema_path)
        return con if getattr(con, "available", lambda: True)() else None


def ctx(request: Request) -> Context:
    return request.app.state.ctx


SIGNED_OUT = {"missing": "Sign in to continue.",
              "expired": "Your session ended after a period without activity. Sign in again.",
              "account_changed": "Your account changed. Sign in again."}


def user(request: Request, c: Context = Depends(ctx)) -> sv.User:
    u, why = session.current(c.engine, c.s, request.cookies.get(session.COOKIE))
    if u is None:
        raise ApiError(401, SIGNED_OUT[why], reason=why)
    return u


def _public_run(r: dict) -> dict:
    """A run without its folder on the server and its policy list, which the screens have no use for."""
    return {k: v for k, v in r.items() if k not in ("path", "policies")}


class SignIn(BaseModel):
    name: str
    password: str


def _public_proposal(p: dict) -> dict:
    """A proposal without the server's file paths (the saved source copy, where an approval was written)."""
    out = {k: v for k, v in p.items() if k != "applied"}
    out["source"] = {k: v for k, v in p["source"].items() if k != "snapshot_file"}
    return out


class ProposalDecision(BaseModel):
    approve: bool
    note: str = ""


class ItemAction(BaseModel):
    action: str
    note: str = ""


# Sent with every response: no framing, no type sniffing, no referrer to other sites, and a page that loads only
# from this server. Charts set inline styles, hence 'unsafe-inline' for styles only.
PAGE_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
                               "font-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; "
                               "form-action 'self'",
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "same-origin",
}


def create_app(s: Settings, web_dir: Path | None = None) -> FastAPI:
    app = FastAPI(title="Sentinel API", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.ctx = Context(s)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        if request.url.path.startswith("/api/"):
            # A custom header cannot be sent by a plain cross-site form; with SameSite=Strict cookies
            # this stops another site from acting as the signed-in user.
            if request.method not in SAFE_METHODS and request.headers.get(CSRF_HEADER) != "1":
                return JSONResponse({"error": "Refused: this request did not come from the Sentinel screens."},
                                    status_code=403)
            response = await call_next(request)
            response.headers["Cache-Control"] = "no-store"
        else:
            response = await call_next(request)
            if not request.url.path.startswith("/assets/"):
                response.headers["Cache-Control"] = "no-cache"     # index.html: always check for a new build
        response.headers.update(PAGE_HEADERS)
        return response

    @app.exception_handler(ApiError)
    async def _api_error(_, e: ApiError):
        return JSONResponse({"error": e.message, **e.extra}, status_code=e.status)

    @app.exception_handler(sv.AccessDenied)
    async def _denied(_, e: sv.AccessDenied):
        return JSONResponse({"error": f"Not allowed: {e}"}, status_code=403)

    @app.exception_handler(sv.ActionError)
    async def _action(_, e: sv.ActionError):
        msg = str(e)
        return JSONResponse({"error": msg}, status_code=404 if msg.startswith("no ") else 400)

    @app.exception_handler(ValueError)
    async def _value(_, e: ValueError):
        return JSONResponse({"error": str(e)}, status_code=400)

    @app.exception_handler(RequestValidationError)
    async def _invalid(_, e: RequestValidationError):
        fields = ", ".join(".".join(str(x) for x in err["loc"][1:]) for err in e.errors())
        return JSONResponse({"error": f"The request is missing or has a wrong value for: {fields}."}, status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_, e: StarletteHTTPException):
        return JSONResponse({"error": "Not found." if e.status_code == 404 else str(e.detail)}, status_code=e.status_code)

    # ------------------------------------------------------------ sign-in
    @app.get("/api/public")
    def public(c: Context = Depends(ctx)):
        return sv.public_facts(c.s)

    @app.post("/api/session")
    def sign_in(body: SignIn, request: Request, response: Response, c: Context = Depends(ctx)):
        u = access.authenticate(c.s, body.name, body.password)
        if u is None:
            raise ApiError(401, "Name or password not recognised.", reason="bad_credentials")
        session.end(c.engine, c.s, request.cookies.get(session.COOKIE), "signed_out")
        token = session.start(c.engine, u)
        response.set_cookie(session.COOKIE, token, httponly=True, samesite="strict", path="/",
                            secure="https" in (request.url.scheme, request.headers.get("x-forwarded-proto")))
        return sv.meta(c.s, u)

    @app.get("/api/session")
    def who(u: sv.User = Depends(user), c: Context = Depends(ctx)):
        return sv.meta(c.s, u)

    @app.delete("/api/session", status_code=204)
    def sign_out(request: Request, c: Context = Depends(ctx)):
        session.end(c.engine, c.s, request.cookies.get(session.COOKIE), "signed_out")
        r = Response(status_code=204)
        r.delete_cookie(session.COOKIE, path="/")
        return r

    @app.get("/api/meta")
    def meta(u: sv.User = Depends(user), c: Context = Depends(ctx)):
        return sv.meta(c.s, u)

    # ------------------------------------------------------------ analyst: the alert queue
    @app.get("/api/queue/runs")
    def queue_runs(u: sv.User = Depends(user), c: Context = Depends(ctx)):
        sv.require(c.s, u, "queue.view")
        return [_public_run(r) for r in sv.queue_runs(c.engine)]

    @app.get("/api/queue/{run_id}")
    def queue(run_id: str, decided: bool = False, all: bool = False, u: sv.User = Depends(user),
              c: Context = Depends(ctx)):
        return sv.queue(c.engine, c.s, u, run_id, only_above_cutoff=not all, include_decided=decided,
                        connector=c.connector)

    @app.get("/api/queue/{run_id}/{item_id}")
    def queue_item(run_id: str, item_id: str, u: sv.User = Depends(user), c: Context = Depends(ctx)):
        return sv.item_detail(c.engine, c.s, u, c.connector, run_id, item_id)

    @app.post("/api/queue/{run_id}/{item_id}/actions")
    def queue_act(run_id: str, item_id: str, body: ItemAction, u: sv.User = Depends(user),
                  c: Context = Depends(ctx)):
        message = sv.act_on_item(c.engine, c.s, u, c.connector, run_id, item_id, body.action, body.note)
        status = sv.QUEUE_DECISIONS.get(body.action)
        return {"message": message, "status": status}

    # ------------------------------------------------------------ officer: watcher proposals
    @app.get("/api/proposals")
    def proposals(decided: bool = False, u: sv.User = Depends(user), c: Context = Depends(ctx)):
        return [_public_proposal(p) for p in sv.proposals(c.s, u, include_decided=decided)]

    @app.get("/api/proposals/{pid}")
    def proposal(pid: str, u: sv.User = Depends(user), c: Context = Depends(ctx)):
        return _public_proposal(sv.proposal(c.s, u, pid))

    @app.post("/api/proposals/{pid}/decision")
    def decide_proposal(pid: str, body: ProposalDecision, u: sv.User = Depends(user), c: Context = Depends(ctx)):
        message = sv.decide_proposal(c.engine, c.s, u, pid, body.approve, body.note)
        return {"message": message, "proposal": _public_proposal(sv.proposal(c.s, u, pid))}

    # ------------------------------------------------------------ auditor: compliance and audit
    @app.get("/api/runs")
    def runs(u: sv.User = Depends(user), c: Context = Depends(ctx)):
        return [_public_run(r) for r in sv.runs_list(c.engine, c.s, u)]

    @app.get("/api/runs/{run_id}/policies")
    def by_policy(run_id: str, u: sv.User = Depends(user), c: Context = Depends(ctx)):
        return sv.compliance_by_policy(c.engine, c.s, u, run_id)

    @app.get("/api/runs/{run_id}/fatf")
    def by_fatf(run_id: str, u: sv.User = Depends(user), c: Context = Depends(ctx)):
        return sv.compliance_by_fatf(c.engine, c.s, u, run_id)

    @app.get("/api/trend")
    def trend(u: sv.User = Depends(user), c: Context = Depends(ctx)):
        return sv.trend(c.engine, c.s, u)

    @app.get("/api/audit")
    def audit(event: str | None = None, limit: int = 500, u: sv.User = Depends(user), c: Context = Depends(ctx)):
        return sv.audit_trail(c.s, u, event=event, limit=max(1, min(limit, 5000)), connector=c.connector)

    @app.post("/api/runs/{run_id}/evidence")
    def evidence(run_id: str, u: sv.User = Depends(user), c: Context = Depends(ctx)):
        path = sv.export_evidence(c.engine, c.s, u, run_id)
        return FileResponse(path, media_type="application/zip", filename=path.name)

    # ------------------------------------------------------------ data scientist: models
    @app.get("/api/models")
    def models(u: sv.User = Depends(user), c: Context = Depends(ctx)):
        return sv.model_status(c.s, u)

    @app.get("/api/models/feedback")
    def feedback(u: sv.User = Depends(user), c: Context = Depends(ctx)):
        return sv.feedback_volume(c.s, u)

    @app.post("/api/models/drift")
    def drift(u: sv.User = Depends(user), c: Context = Depends(ctx)):
        return sv.drift_check(c.engine, c.s, u)

    @app.post("/api/models/{kind}/retrain")
    def retrain(kind: str, u: sv.User = Depends(user), c: Context = Depends(ctx)):
        # An ordinary request for v1 (spec, open decision 3): it can take a minute or more on the full dataset.
        if c.s.extra.get("hosted"):
            raise ApiError(400, "Retraining runs only on a local copy of Sentinel, not on the hosted demo: "
                                "building a model takes longer than the host allows and its files are not kept.")
        r = sv.retrain(c.engine, c.s, u, kind)
        return {**r, "card": Path(r["card"]).name}

    # ------------------------------------------------------------ the built screens
    if web_dir is not None and (Path(web_dir) / "index.html").exists():
        from fastapi.staticfiles import StaticFiles
        app.mount("/", StaticFiles(directory=Path(web_dir), html=True), name="web")

    return app
