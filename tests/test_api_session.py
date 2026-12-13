"""Step 6.1: the web API's sign-in, sessions, forged-request guard and error codes."""
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from amlengine.api import session
from amlengine.api.app import create_app
from amlengine.dashboard import access, db
from tests.dashboard_env import build_world

PW = "correct horse battery"
H = {"X-Sentinel": "1"}
ROLES = (("Ana", "analyst"), ("Olu", "officer"), ("Ada", "auditor"), ("Dee", "data_scientist"))


@pytest.fixture(scope="module")
def world(tmp_path_factory):
    s = build_world(tmp_path_factory.mktemp("api"))
    for name, role in ROLES:
        access.add_user(s, name, role, PW, "admin")
    return s


@pytest.fixture
def client(world):
    return TestClient(create_app(world), base_url="http://localhost")


def sign_in(c, name="Ana", pw=PW, headers=H):
    return c.post("/api/session", json={"name": name, "password": pw}, headers=headers)


def events(s):
    return [json.loads(x) for x in s.audit_path.read_text().splitlines()]


def test_public_facts_say_nothing_about_customers(client):
    r = client.get("/api/public")
    assert r.status_code == 200
    assert set(r.json()) == {"policies", "profile_version", "users_set_up", "demo", "demo_accounts"} and r.json()["demo"] is False
    assert r.json()["policies"] >= 12 and r.json()["users_set_up"] is True


@pytest.mark.parametrize("name,role", ROLES)
def test_each_role_signs_in_and_gets_its_own_permissions(world, client, name, role):
    r = sign_in(client, name)
    assert r.status_code == 200
    m = r.json()
    assert m["user"] == {"name": name, "role": role, "title": world.roles[role]["title"]}
    assert m["can"] == world.roles[role]["can"]
    assert m["sees_personal_data"] == bool(world.roles[role].get("sees_personal_data"))
    assert "CDD-01" in m["policy_titles"]
    assert client.get("/api/meta").json() == m == client.get("/api/session").json()


def test_the_cookie_is_http_only_strict_and_only_its_hash_is_stored(world, client):
    r = sign_in(client)
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    token = client.cookies.get(session.COOKIE)
    with db.connect(world.database_url).connect() as cx:
        stored = [row.token_sha256 for row in cx.execute(select(db.sessions))]
    assert token not in stored and session._hash(token) in stored


def test_a_wrong_password_is_401_with_one_message_and_audited(world, client):
    before = len(events(world))
    for name in ("Ana", "Nobody"):
        r = sign_in(client, name, "not the password")
        assert r.status_code == 401 and r.json()["error"] == "Name or password not recognised."
    assert [e["event"] for e in events(world)[before:]] == ["dashboard_sign_in_failed"] * 2
    assert session.COOKIE not in client.cookies


def test_no_session_is_401(client):
    for path in ("/api/meta", "/api/session"):
        r = client.get(path)
        assert r.status_code == 401 and r.json()["reason"] == "missing"


def test_writes_without_the_header_are_refused(world, client):
    before = len(events(world))
    r = sign_in(client, headers={})
    assert r.status_code == 403 and "Sentinel screens" in r.json()["error"]
    assert len(events(world)) == before                     # refused before the password was even checked
    sign_in(client)
    assert client.delete("/api/session").status_code == 403
    assert client.get("/api/meta").status_code == 200       # still signed in


def test_sign_out_ends_the_session_and_is_audited(world, client):
    sign_in(client, "Olu")
    token = client.cookies.get(session.COOKIE)
    assert client.delete("/api/session", headers=H).status_code == 204
    e = events(world)[-1]
    assert e["event"] == "dashboard_sign_out" and e["actor"] == "Olu"
    client.cookies.set(session.COOKIE, token)               # an old cookie no longer works
    assert client.get("/api/meta").status_code == 401


def test_idle_sessions_expire(world, client):
    sign_in(client, "Ada")
    token = client.cookies.get(session.COOKIE)
    old = (datetime.now(timezone.utc) - timedelta(minutes=world.extra["session_minutes"] + 1)).isoformat()
    with db.connect(world.database_url).begin() as cx:
        cx.execute(update(db.sessions).where(db.sessions.c.token_sha256 == session._hash(token)).values(last_seen=old))
    r = client.get("/api/meta")
    assert r.status_code == 401 and r.json()["reason"] == "expired"
    e = events(world)[-1]
    assert e["event"] == "dashboard_session_ended" and e["details"]["reason"] == "expired"


def test_activity_keeps_a_session_alive(world, client):
    sign_in(client, "Dee")
    token = session._hash(client.cookies.get(session.COOKIE))
    near = (datetime.now(timezone.utc) - timedelta(minutes=world.extra["session_minutes"] - 1)).isoformat()
    eng = db.connect(world.database_url)
    with eng.begin() as cx:
        cx.execute(update(db.sessions).where(db.sessions.c.token_sha256 == token).values(last_seen=near))
    assert client.get("/api/meta").status_code == 200
    with eng.connect() as cx:
        seen = cx.execute(select(db.sessions.c.last_seen).where(db.sessions.c.token_sha256 == token)).scalar_one()
    assert seen > near


def test_removing_a_user_ends_their_session(world, client):
    access.add_user(world, "Tem", "analyst", PW, "admin")
    sign_in(client, "Tem")
    access.remove_user(world, "Tem", "admin")
    r = client.get("/api/meta")
    assert r.status_code == 401 and r.json()["reason"] == "account_changed"


def test_the_lockout_holds_through_the_api(world, client):
    access.add_user(world, "Lou", "analyst", PW, "admin")
    for _ in range(5):
        assert sign_in(client, "Lou", "guess guess guess").status_code == 401
    assert sign_in(client, "Lou").status_code == 401
    assert events(world)[-1]["event"] == "dashboard_sign_in_locked"


def test_a_malformed_sign_in_is_422_in_plain_words(client):
    r = client.post("/api/session", json={"name": "Ana"}, headers=H)
    assert r.status_code == 422 and "password" in r.json()["error"]


def test_unknown_paths_are_404_json(client):
    r = client.get("/api/nothing-here")
    assert r.status_code == 404 and r.json() == {"error": "Not found."}


def test_api_responses_are_not_cached(client):
    assert client.get("/api/public").headers["cache-control"] == "no-store"
