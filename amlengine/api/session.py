"""Web sessions: a random token in an HttpOnly cookie, its hash in the `sessions` table.

A session ends after `session_minutes` without activity, on sign-out, or as soon as the
user is removed from the users file or given another role. Each ending is audited.
"""
from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, insert, select, update

from ..audit import AuditLog
from ..dashboard import db
from ..dashboard.access import load_users
from ..dashboard.services import User
from ..dashboard.settings import Settings

COOKIE = "sentinel_session"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(t: datetime) -> str:
    return t.isoformat(timespec="seconds")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def start(engine, user: User) -> str:
    """A new session for a user who has just signed in. Returns the token for the cookie."""
    token = secrets.token_urlsafe(32)
    now = _iso(_now())
    with engine.begin() as cx:
        cx.execute(insert(db.sessions), [{"token_sha256": _hash(token), "user": user.name, "role": user.role,
                                          "created": now, "last_seen": now}])
    return token


def end(engine, s: Settings, token: str | None, reason: str = "signed_out") -> User | None:
    """Close a session. `reason` is signed_out, expired or account_changed."""
    if not token:
        return None
    h = _hash(token)
    with engine.begin() as cx:
        row = cx.execute(select(db.sessions).where(db.sessions.c.token_sha256 == h)).mappings().first()
        if row is None:
            return None
        cx.execute(delete(db.sessions).where(db.sessions.c.token_sha256 == h))
    event = "dashboard_sign_out" if reason == "signed_out" else "dashboard_session_ended"
    AuditLog(s.audit_path).record(event, row["user"], {"role": row["role"], "reason": reason, "via": "web"})
    return User(row["user"], row["role"])


def current(engine, s: Settings, token: str | None) -> tuple[User | None, str | None]:
    """The session's user and None, or None and why there is no user (missing, expired, account_changed)."""
    if not token:
        return None, "missing"
    h = _hash(token)
    with engine.connect() as cx:
        row = cx.execute(select(db.sessions).where(db.sessions.c.token_sha256 == h)).mappings().first()
    if row is None:
        return None, "missing"
    limit = timedelta(minutes=float(s.extra.get("session_minutes", 30)))
    if _now() - datetime.fromisoformat(row["last_seen"]) > limit:
        end(engine, s, token, "expired")
        return None, "expired"
    account = load_users(s.users_file).get(row["user"])
    if not account or account.get("role") != row["role"] or row["role"] not in s.roles:
        end(engine, s, token, "account_changed")
        return None, "account_changed"
    with engine.begin() as cx:
        cx.execute(update(db.sessions).where(db.sessions.c.token_sha256 == h).values(last_seen=_iso(_now())))
    return User(row["user"], row["role"]), None
