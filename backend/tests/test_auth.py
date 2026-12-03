"""Authentication: OIDC login (against a fake provider), sessions, CSRF, logout, WebSocket auth."""
from __future__ import annotations

from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import pytest
from fastapi.testclient import TestClient

from app import db
from app.config import Settings
from app.db import session_scope
from app.devtools import seed_demo_people
from app.main import app
from app.models import AuthSession, Membership
from app.runtime import build_runtime, set_runtime
from app.services import orgs
from app.util import utcnow
from tests.conftest import h
from tests.fake_idp import CLIENT_ID, CLIENT_SECRET, ISSUER, FakeIdP


@pytest.fixture
def idp():
    return FakeIdP()


@pytest.fixture
def sso(tmp_path, idp):
    s = Settings(db_url=f"sqlite:///{(tmp_path / 'sso.db').as_posix()}", llm_provider="mock", bus="local",
                 step_delay_seconds=0, oidc_issuer=ISSUER, oidc_client_id=CLIENT_ID,
                 oidc_client_secret=CLIENT_SECRET, _env_file=None)
    db.configure(s.db_url)
    set_runtime(build_runtime(settings=s, oidc_http=idp.http()))
    with TestClient(app) as c:
        seed_demo_people()
        yield c
    set_runtime(None)
    db.get_engine().dispose()


def sign_in(c: TestClient, idp: FakeIdP, claims: dict, return_to: str = "/inbox"):
    r = c.get("/auth/login", params={"return_to": return_to}, follow_redirects=False)
    assert r.status_code == 303, r.text
    assert r.headers["location"].startswith(ISSUER)
    code, state = idp.authorize(r.headers["location"], claims)
    return c.get("/auth/callback", params={"code": code, "state": state}, follow_redirects=False)


ALICE = {"sub": "kc-alice", "email": "alice@acme.example", "email_verified": True, "name": "Alice Chen",
         "organization": ["acme"]}


def test_sso_login_creates_a_session_and_links_the_identity(sso, idp):
    r = sign_in(sso, idp, ALICE)
    assert r.status_code == 303 and r.headers["location"] == "/inbox"
    cookie = r.headers["set-cookie"]
    assert "HttpOnly" in cookie and "SameSite=lax" in cookie.replace("Lax", "lax")
    me = sso.get("/api/me").json()
    assert me["user"]["id"] == "alice" and me["org"]["slug"] == "acme" and me["membership"]["role"] == "owner"
    assert me["csrf_token"]
    assert idp.token_calls[0]["code_verifier"]  # PKCE was used
    # second login with the same subject finds the same user through the stored identity
    sso.cookies.clear()
    assert sign_in(sso, idp, {**ALICE, "email": "alice.chen@acme.example"}).status_code == 303
    assert sso.get("/api/me").json()["user"]["id"] == "alice"


@pytest.mark.parametrize("tamper", ["wrong_key", "wrong_nonce"])
def test_tampered_id_tokens_are_rejected(sso, idp, tamper):
    if tamper == "wrong_key":
        idp.sign_with_other_key = True
    else:
        idp.override_nonce = "attacker"
    r = sign_in(sso, idp, ALICE)
    assert r.status_code == 303 and r.headers["location"].startswith("/login?error=")
    assert sso.get("/api/me").status_code == 401


def test_state_is_single_use_and_bound_to_the_browser(sso, idp):
    r = sso.get("/auth/login", follow_redirects=False)
    code, state = idp.authorize(r.headers["location"], ALICE)
    other_browser = TestClient(app)  # no binding cookie: someone else's callback link pasted into this browser
    bad = other_browser.get("/auth/callback", params={"code": code, "state": state}, follow_redirects=False)
    assert bad.headers["location"].startswith("/login?error=")
    # the state was consumed by that attempt, so the original browser cannot reuse it either
    again = sso.get("/auth/callback", params={"code": code, "state": state}, follow_redirects=False)
    assert again.headers["location"].startswith("/login?error=")


def test_return_to_cannot_redirect_off_site(sso, idp):
    for evil in ("//evil.example/x", "https://evil.example", "/\\evil.example"):
        sso.cookies.clear()
        r = sign_in(sso, idp, ALICE, return_to=evil)
        assert r.headers["location"] == "/", evil


def test_unknown_people_need_an_invitation_or_jit(sso, idp):
    stranger = {"sub": "kc-x", "email": "x@elsewhere.example", "email_verified": True, "name": "X"}
    r = sign_in(sso, idp, stranger)
    assert "not+a+member" in r.headers["location"] or "not%20a%20member" in r.headers["location"]
    # Acme allows just-in-time provisioning for people the IdP says belong to the "acme" organization
    newbie = {"sub": "kc-n", "email": "newbie@acme.example", "email_verified": True, "name": "New Bie",
              "organization": {"acme": {}}}
    sso.cookies.clear()
    assert sign_in(sso, idp, newbie).headers["location"] == "/inbox"
    me = sso.get("/api/me").json()
    assert me["user"]["email"] == "newbie@acme.example" and me["membership"]["role"] == "member"


def test_unverified_email_is_not_trusted_for_account_linking(sso, idp):
    r = sign_in(sso, idp, {**ALICE, "sub": "kc-impostor", "email_verified": False})
    assert r.headers["location"].startswith("/login?error=")


def test_invitation_is_accepted_on_first_sign_in(sso, idp):
    with session_scope() as s:
        owner = orgs.get_membership(s, "acme-org", "alice")
        orgs.invite_member(s, owner, email="erin@acme.example", name="Erin")
    r = sign_in(sso, idp, {"sub": "kc-erin", "email": "erin@acme.example", "email_verified": True})
    assert r.headers["location"] == "/inbox"
    assert sso.get("/api/me").json()["org"]["slug"] == "acme"


def test_logout_revokes_the_session_and_returns_the_idp_logout_url(sso, idp):
    sign_in(sso, idp, ALICE)
    csrf = sso.get("/api/me").json()["csrf_token"]
    assert sso.post("/auth/logout").status_code == 403  # CSRF token required
    r = sso.post("/auth/logout", headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200
    q = parse_qs(urlparse(r.json()["logout_url"]).query)
    assert q["id_token_hint"] and q["post_logout_redirect_uri"]
    assert sso.get("/api/me").status_code == 401


# ----------------------------------------------------------------------------------------------- sessions
def test_forged_identity_headers_are_ignored(client, people):
    assert client.get("/api/me", headers={"X-User-Id": "alice"}).status_code == 401
    assert client.get("/api/extensyvs", headers={"Cookie": "extensyv_session=forged"}).status_code == 401


def test_mutations_need_the_csrf_token_and_same_origin(client, people):
    cookie = {"Cookie": h("alice")["Cookie"]}
    body = {"title": "x", "start_time": "2030-01-01T00:00:00Z"}
    assert client.post("/api/extensyvs", json=body, headers=cookie).status_code == 403
    assert client.post("/api/extensyvs", json=body, headers={**cookie, "X-CSRF-Token": "nope"}).status_code == 403
    assert client.post("/api/extensyvs", json=body,
                       headers={**h("alice"), "Origin": "https://evil.example"}).status_code == 403
    assert client.post("/api/extensyvs", json=body,
                       headers={**h("alice"), "Origin": "http://localhost:5173"}).status_code == 201


def test_idle_and_absolute_timeouts(client, people):
    headers = h("alice")
    assert client.get("/api/me", headers=headers).status_code == 200
    with session_scope() as s:
        row = s.exec(__import__("sqlmodel").select(AuthSession).where(AuthSession.user_id == "alice")).first()
        row.last_seen_at = utcnow() - timedelta(days=1)
        s.add(row)
        s.commit()
    assert client.get("/api/me", headers=headers).status_code == 401


def test_deactivated_members_lose_access_immediately(client, people):
    headers = h("bob")
    assert client.get("/api/me", headers=headers).status_code == 200
    with session_scope() as s:
        m = s.exec(__import__("sqlmodel").select(Membership).where(Membership.user_id == "bob")).first()
        m.status = "deactivated"
        s.add(m)
        s.commit()
    assert client.get("/api/me", headers=headers).status_code == 401


def test_dev_login_is_off_unless_enabled(client, people):
    assert client.post("/auth/dev-login", json={"email": "alice@acme.example"}).status_code == 404
    assert client.get("/auth/config").json() == {"sso": False, "dev_login": False}


def test_websocket_requires_a_session_and_our_origin(client, people):
    with pytest.raises(Exception):
        with client.websocket_connect("/ws") as ws:
            ws.receive_json()
    with pytest.raises(Exception):
        with client.websocket_connect("/ws", headers={**h("alice"), "Origin": "https://evil.example"}) as ws:
            ws.receive_json()
    with client.websocket_connect("/ws", headers={**h("alice"), "Origin": "http://localhost:5173"}) as ws:
        ws.send_json({"type": "ping"})
        assert ws.receive_json() == {"type": "pong"}


def test_production_settings_refuse_unsafe_configuration():
    with pytest.raises(ValueError) as e:
        Settings(env="production", _env_file=None)
    msg = str(e.value)
    for needle in ("OIDC_ISSUER", "PostgreSQL", "https", "REDIS_URL", "DATA_ENCRYPTION_KEYS"):
        assert needle in msg
    with pytest.raises(ValueError):
        Settings(env="production", dev_login_enabled=True, oidc_issuer=ISSUER, oidc_client_id="x",
                 db_url="postgresql://u:p@db/extensyv", public_url="https://app.example", redis_url="redis://r",
                 _env_file=None)
    ok = Settings(env="production", oidc_issuer=ISSUER, oidc_client_id="x", db_url="postgresql://u:p@db/extensyv",
                  public_url="https://app.example", redis_url="redis://r",
                  data_encryption_keys="k1:" + "A" * 43 + "=", _env_file=None)
    assert ok.cookie_name == "__Host-extensyv_session" and ok.secure_cookies and not ok.show_docs
