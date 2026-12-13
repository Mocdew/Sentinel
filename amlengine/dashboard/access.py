"""Sign-in, roles and hiding personal data.

A local users file for the demo: each user has one role and a password stored as a
salted scrypt hash (never the password). It is git-ignored. A bank would replace
this with its own single sign-on; the screens only need a name and a role.

Personal data (names, dates of birth, account numbers) is shown in full only to
roles with `sees_personal_data: true` in config/dashboard.yaml; others see it masked,
including inside free text such as audit-log details.
"""
from __future__ import annotations

import getpass
import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timezone
from pathlib import Path

import yaml

from ..audit import AuditLog
from .services import User
from .settings import Settings

N, R, P = 2 ** 14, 8, 1
MIN_PASSWORD = 12


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P)
    return f"scrypt${N}${R}${P}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, n, r, p, salt, digest = stored.split("$")
        got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=int(n), r=int(r), p=int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got.hex(), digest)


def load_users(path: Path) -> dict:
    path = Path(path)
    return (yaml.safe_load(path.read_text()) or {}).get("users", {}) if path.exists() else {}


def save_users(path: Path, users: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("# Dashboard sign-ins. Passwords are salted scrypt hashes. Keep this file out of version control.\n"
                    + yaml.safe_dump({"users": users}, sort_keys=True))
    os.chmod(path, 0o600)


def add_user(s: Settings, name: str, role: str, password: str, actor: str) -> None:
    name = name.strip()
    if role not in s.roles:
        raise ValueError(f"unknown role {role}; roles: {', '.join(s.roles)}")
    if not name:
        raise ValueError("a user needs a name")
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"passwords need at least {MIN_PASSWORD} characters")
    users = load_users(s.users_file)
    users[name] = {"role": role, "password": hash_password(password),
                   "created": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    save_users(s.users_file, users)
    AuditLog(s.audit_path).record("dashboard_user_added", actor, {"user": name, "role": role})


def remove_user(s: Settings, name: str, actor: str) -> bool:
    users = load_users(s.users_file)
    if name not in users:
        return False
    del users[name]
    save_users(s.users_file, users)
    AuditLog(s.audit_path).record("dashboard_user_removed", actor, {"user": name})
    return True


def seed_demo_accounts(s: Settings) -> list[str]:
    """Create or reset the `demo_accounts` from config/dashboard.yaml in the users file.
    Returns the names that were added or changed; ones already matching are left alone."""
    users, done = load_users(s.users_file), []
    for a in s.extra.get("demo_accounts", []):
        u = users.get(a["name"])
        if u and u.get("role") == a["role"] and check_password(a["password"], u["password"]):
            continue
        add_user(s, a["name"], a["role"], a["password"], "demo-accounts")
        done.append(a["name"])
    return done


LOCKOUT_FAILURES, LOCKOUT_MINUTES = 5, 15


def _recent_failures(s: Settings, name: str) -> int:
    import json
    from datetime import timedelta
    if not s.audit_path.exists():
        return 0
    since = datetime.now(timezone.utc) - timedelta(minutes=LOCKOUT_MINUTES)
    n = 0
    for line in s.audit_path.read_text().splitlines():
        if '"dashboard_sign_in' not in line:
            continue
        e = json.loads(line)
        if e["actor"] != name or datetime.fromisoformat(e["ts"]) < since:
            continue
        n = n + 1 if e["event"] == "dashboard_sign_in_failed" else 0   # a good sign-in resets the count
    return n


def authenticate(s: Settings, name: str, password: str) -> User | None:
    """The user if the name and password match; every attempt is in the audit log.
    After 5 failures in 15 minutes a name is locked until the 15 minutes pass."""
    name = (name or "").strip()
    if _recent_failures(s, name) >= LOCKOUT_FAILURES:
        AuditLog(s.audit_path).record("dashboard_sign_in_locked", name or "-", {})
        return None
    users = load_users(s.users_file)
    u = users.get(name)
    # check a dummy hash for unknown names too, so timing doesn't reveal which names exist
    ok = check_password(password or "", u["password"] if u else hash_password("x", b"0" * 16))
    ok = ok and bool(u) and u.get("role") in s.roles
    AuditLog(s.audit_path).record("dashboard_sign_in" if ok else "dashboard_sign_in_failed", name or "-",
                                  {"role": u["role"] if ok else None})
    return User(name, u["role"]) if ok else None


def users_command(s: Settings, rest: list[str]) -> int:
    actor = getpass.getuser()
    if not rest or rest[0] == "list":
        users = load_users(s.users_file)
        if not users:
            print(f"No users yet in {s.users_file}. Add one: amlengine dashboard users add NAME ROLE")
        for name, u in sorted(users.items()):
            print(f"  {name:24} {u['role']:16} added {u.get('created', '-')}")
        return 0
    if rest[0] == "add" and len(rest) == 3:
        if rest[2] not in s.roles:
            print(f"Not added: unknown role {rest[2]}; roles: {', '.join(s.roles)}")
            return 1
        pw = os.environ.get("SENTINEL_NEW_PASSWORD") or getpass.getpass(f"Password for {rest[1]}: ")
        if not os.environ.get("SENTINEL_NEW_PASSWORD") and getpass.getpass("Again: ") != pw:
            print("The passwords did not match.")
            return 1
        try:
            add_user(s, rest[1], rest[2], pw, actor)
        except ValueError as e:
            print(f"Not added: {e}")
            return 1
        print(f"Added {rest[1]} as {s.roles[rest[2]]['title']}.")
        return 0
    if rest[0] == "remove" and len(rest) == 2:
        print(f"Removed {rest[1]}." if remove_user(s, rest[1], actor) else f"No user {rest[1]}.")
        return 0
    print("Use: amlengine dashboard users list | add NAME ROLE | remove NAME   (roles: " + ", ".join(s.roles) + ")")
    return 2


# ------------------------------------------------------------------ hiding personal data
def mask_name(name: str) -> str:
    return " ".join(w[0] + "*" * (len(w) - 1) if w else w for w in str(name).split(" "))


def mask_account(acct: str) -> str:
    a = str(acct)
    return "*" * max(len(a) - 4, 0) + a[-4:] if len(a) > 4 else "****"


NAME_FIELDS = {"full_name", "counterparty_name", "originator_name", "beneficiary_name"}
ACCOUNT_FIELDS = {"counterparty_account", "originator_account", "beneficiary_account"}
HIDDEN_FIELDS = {"date_of_birth", "originator_address_or_id"}


def sees_personal_data(s: Settings, user: User) -> bool:
    return bool(s.roles.get(user.role, {}).get("sees_personal_data"))


def mask_record(rec: dict) -> dict:
    out = {}
    for k, v in rec.items():
        if v in (None, ""):
            out[k] = v
        elif k in NAME_FIELDS:
            out[k] = mask_name(v)
        elif k in ACCOUNT_FIELDS:
            out[k] = mask_account(v)
        elif k in HIDDEN_FIELDS:
            out[k] = "(hidden)"
        else:
            out[k] = v
    return out


class Redactor:
    """Masks customer names wherever they appear in free text (notes, audit details)."""

    def __init__(self, connector):
        names = []
        if connector is not None:
            for c in connector.ds.tables["customers"]:
                if c.get("full_name"):
                    names.append(c["full_name"])
        names = sorted(set(names), key=len, reverse=True)
        self.rx = re.compile("|".join(re.escape(n) for n in names)) if names else None

    def __call__(self, text) -> str:
        text = str(text)
        return self.rx.sub(lambda m: mask_name(m.group(0)), text) if self.rx else text
