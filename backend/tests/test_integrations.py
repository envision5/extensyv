"""Integrations: OAuth connections, request verification (Slack, Jira, Linear, Asana, Bot Framework JWT) and
action-item sync with Jira, Linear and Asana, all against fake provider APIs (httpx.MockTransport)."""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qs, urlparse

import pytest
from sqlmodel import select

from app import crypto
from app.db import session_scope
from app.integrations import connections, slack, sync, teams
from app.integrations.http import NotConnected
from app.models import ActionItem, AuditEvent, IntegrationConnection, IntegrationJob, IntegrationOAuthState, LedgerEvent
from app.services import actions
from app.util import utcnow
from tests.conftest import h

from .test_integrations_fakes import (  # noqa: F401  (fixture)
    ORG,
    SERVICE_URL,
    FakeBotFramework,
    activity,
    b64url_sha256,
    body,
    connect,
    fake,
    form,
    run_jobs,
    sign_hex,
)


def _query(url: str) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(urlparse(url).query).items()}


def _callback(client, provider: str, user: str, state: str, code: str = "code-1"):
    return client.get(f"/integrations/callback/{provider}", params={"code": code, "state": state},
                      headers=h(user), follow_redirects=False)


# ----------------------------------------------------------------------------------------------- OAuth
def test_oauth_connect_jira_state_is_single_use_and_tokens_are_encrypted(client, people, fake):
    seen = {}

    @fake.on("POST", r"https://auth\.atlassian\.com/oauth/token")
    def token(r):
        seen["token"] = body(r)
        return {"access_token": "jira-at-1", "refresh_token": "jira-rt-1", "expires_in": 3600,
                "scope": "read:jira-work write:jira-work offline_access"}
    fake.json("GET", r"https://api\.atlassian\.com/oauth/token/accessible-resources",
              [{"id": "cloud-1", "url": "https://acme.atlassian.net", "name": "acme", "scopes": ["write:jira-work"]}])

    assert client.post("/api/integrations/jira/connect", json={}, headers=h("bob")).status_code == 403
    r = client.post("/api/integrations/jira/connect", json={"return_to": "/admin/integrations"}, headers=h("alice"))
    assert r.status_code == 200, r.text
    q = _query(r.json()["authorize_url"])
    assert r.json()["authorize_url"].startswith("https://auth.atlassian.com/authorize?")
    assert q["audience"] == "api.atlassian.com" and q["client_id"] == "jira-id" and "offline_access" in q["scope"]
    assert q["redirect_uri"] == "http://localhost:5173/integrations/callback/jira"

    # someone else's browser cannot complete it, and the state is burnt by the attempt
    bad = _callback(client, "jira", "bob", q["state"])
    assert bad.status_code == 303 and "status=error" in bad.headers["location"]
    assert _callback(client, "jira", "alice", q["state"]).headers["location"].find("status=error") > 0

    q = _query(client.post("/api/integrations/jira/connect", json={"return_to": "/admin/integrations"},
                           headers=h("alice")).json()["authorize_url"])
    ok = _callback(client, "jira", "alice", q["state"])
    assert ok.status_code == 303 and ok.headers["location"].startswith("/admin/integrations?integration=jira"
                                                                        "&status=connected")
    assert seen["token"]["code"] == "code-1" and seen["token"]["client_secret"] == "jira-secret"
    assert seen["token"]["redirect_uri"] == "http://localhost:5173/integrations/callback/jira"
    assert "status=error" in _callback(client, "jira", "alice", q["state"]).headers["location"]  # replay

    with session_scope() as s:
        conn = s.exec(select(IntegrationConnection).where(IntegrationConnection.provider == "jira")).one()
        assert conn.account_id == "cloud-1" and conn.meta["site_url"] == "https://acme.atlassian.net"
        assert "jira-at-1" not in conn.access_token_enc and "jira-rt-1" not in conn.refresh_token_enc
        assert crypto.decrypt_secret(conn.access_token_enc, owner=ORG, purpose="integration:jira:access") == "jira-at-1"
        with pytest.raises(crypto.CryptoError):  # bound to the organization and purpose
            crypto.decrypt_secret(conn.access_token_enc, owner="other-org", purpose="integration:jira:access")
        assert s.exec(select(AuditEvent).where(AuditEvent.event_type == "integration_connected")).first()
    listed = {p["provider"]: p for p in client.get("/api/integrations", headers=h("alice")).json()["providers"]}
    assert listed["jira"]["connected"] and listed["jira"]["account_label"] == "acme"
    assert listed["linear"]["configured"] and not listed["linear"]["connected"]
    assert "jira-at-1" not in json.dumps(listed)
    assert client.get("/api/integrations", headers=h("bob")).status_code == 403


def test_oauth_state_expires_after_ten_minutes(client, people, fake):
    q = _query(client.post("/api/integrations/slack/connect", json={}, headers=h("alice")).json()["authorize_url"])
    assert "code_challenge" not in q and q["scope"] == "chat:write,im:write,users:read,users:read.email"
    with session_scope() as s:
        st = s.get(IntegrationOAuthState, q["state"])
        st.created_at = utcnow() - timedelta(minutes=11)
        s.add(st)
        s.commit()
    assert "status=error" in _callback(client, "slack", "alice", q["state"]).headers["location"]


def test_personal_google_pkce_refresh_and_disconnect(client, people, fake):
    seen: dict = {"refresh": 0}

    @fake.on("POST", r"https://oauth2\.googleapis\.com/token")
    def token(r):
        f = form(r)
        if f["grant_type"] == "authorization_code":
            seen["verifier"] = f["code_verifier"]
            return {"access_token": "g-at-1", "refresh_token": "g-rt-1", "expires_in": 30,
                    "scope": "openid email https://www.googleapis.com/auth/calendar.events"}
        seen["refresh"] += 1
        if f["refresh_token"] == "g-rt-1":
            return {"access_token": "g-at-2", "refresh_token": "g-rt-2", "expires_in": 3600}
        return __import__("httpx").Response(400, json={"error": "invalid_grant"})
    fake.json("GET", r"https://www\.googleapis\.com/oauth2/v3/userinfo",
              {"sub": "g-bob", "email": "bob@acme.example", "email_verified": True})
    fake.json("POST", r"https://oauth2\.googleapis\.com/revoke", {})

    assert client.post("/api/me/integrations/slack", json={}, headers=h("bob")).status_code == 404  # org-only
    url = client.post("/api/me/integrations/google", json={}, headers=h("bob")).json()["authorize_url"]
    q = _query(url)
    assert q["code_challenge_method"] == "S256" and q["access_type"] == "offline" and q["login_hint"] == "bob@acme.example"
    r = _callback(client, "google", "bob", q["state"])
    assert "status=connected" in r.headers["location"], r.headers["location"]
    assert b64url_sha256(seen["verifier"]) == q["code_challenge"]  # PKCE: the verifier matches the challenge
    me = client.get("/api/me/integrations/google", headers=h("bob")).json()
    assert me["connected"] and me["account_label"] == "bob@acme.example"
    assert client.get("/api/me/integrations/google", headers=h("alice")).json()["connected"] is False

    with session_scope() as s:
        conn = s.exec(select(IntegrationConnection).where(IntegrationConnection.owner_key == "bob")).one()
        # personal tokens are bound to the person, not the organization
        assert crypto.decrypt_secret(conn.access_token_enc, owner="bob", purpose="integration:google:access") == "g-at-1"
    assert asyncio.run(connections.access_token(conn.id)) == "g-at-2"  # expired within the margin: refreshed
    assert asyncio.run(connections.access_token(conn.id)) == "g-at-2" and seen["refresh"] == 1  # cached
    with session_scope() as s:
        row = s.get(IntegrationConnection, conn.id)
        assert connections._dec(row, "refresh", row.refresh_token_enc) == "g-rt-2"  # rotated token stored
        row.expires_at = utcnow() - timedelta(minutes=1)
        s.add(row)
        s.commit()
    with pytest.raises(NotConnected):  # g-rt-2 is refused: the connection needs the person again
        asyncio.run(connections.access_token(conn.id))
    with session_scope() as s:
        row = s.get(IntegrationConnection, conn.id)
        assert row.status == "error" and "refresh" in row.last_error

    assert client.delete("/api/me/integrations/google", headers=h("bob")).json()["removed"] is True
    assert fake.find("POST", "oauth2.googleapis.com/revoke")
    with session_scope() as s:
        assert s.get(IntegrationConnection, conn.id) is None
        assert s.exec(select(AuditEvent).where(AuditEvent.event_type == "integration_disconnected")).first()


def test_teams_install_details_and_settings_validation(client, people, fake):
    r = client.post("/api/integrations/teams/connect", json={"tenant_id": "tenant-1"}, headers=h("alice"))
    assert r.status_code == 200 and r.json()["connection"]["connected"] is True
    bad = client.put("/api/integrations/settings", json={"tracker_provider": "jira", "tracker_target": {}},
                     headers=h("alice"))
    assert bad.status_code == 422 and "project_key" in bad.json()["detail"]
    ok = client.put("/api/integrations/settings", headers=h("alice"),
                    json={"tracker_provider": "jira", "tracker_target": {"project_key": "OPS"},
                          "calendar_provider": "google", "files_providers": ["google", "microsoft"],
                          "timezone": "Europe/Berlin", "webhook_secret": "s3cret"})
    assert ok.status_code == 200, ok.text
    out = ok.json()
    assert out["webhook_secret_set"] and "s3cret" not in json.dumps(out)
    assert out["tracker_webhook_url"] == f"http://localhost:5173/integrations/webhooks/jira/{ORG}"
    assert client.put("/api/integrations/settings", json={"timezone": "Mars/Base"}, headers=h("alice")).status_code == 422
    assert client.put("/api/integrations/settings", json={}, headers=h("bob")).status_code == 403


OAUTH_FAKES = {  # provider: (authorize URL prefix, token endpoint, account fakes, expected account_id, label, PKCE)
    "linear": ("https://linear.app/oauth/authorize?", r"https://api\.linear\.app/oauth/token",
               [("POST", r"https://api\.linear\.app/graphql",
                 {"data": {"viewer": {"id": "v1", "email": "alice@acme.example"},
                           "organization": {"id": "lin-org", "name": "Acme Linear", "urlKey": "acme"}}})],
               "lin-org", "Acme Linear", True),
    "asana": ("https://app.asana.com/-/oauth_authorize?", r"https://app\.asana\.com/-/oauth_token",
              [("GET", r"https://app\.asana\.com/api/1\.0/users/me",
                {"data": {"gid": "as-1", "email": "alice@acme.example", "workspaces": [{"gid": "w1", "name": "Acme"}]}})],
              "as-1", "alice@acme.example", True),
    "microsoft": ("https://login.microsoftonline.com/organizations/oauth2/v2.0/authorize?",
                  r"https://login\.microsoftonline\.com/organizations/oauth2/v2\.0/token",
                  [("GET", r"https://graph\.microsoft\.com/v1\.0/me",
                    {"id": "aad-alice", "displayName": "Alice", "mail": "Alice@acme.example"})],
                  "aad-alice", "alice@acme.example", True),
    "slack": ("https://slack.com/oauth/v2/authorize?", r"https://slack\.com/api/oauth\.v2\.access", [],
              "T-ACME", "Acme Slack", False),
}


@pytest.mark.parametrize("provider", sorted(OAUTH_FAKES))
def test_oauth_connect_each_provider(client, people, fake, provider):
    prefix, token_url, account_fakes, account_id, label, pkce = OAUTH_FAKES[provider]
    seen: dict = {}

    @fake.on("POST", token_url)
    def token(r):
        seen["form"], seen["auth"] = form(r), r.headers.get("authorization", "")
        out = {"access_token": f"{provider}-at", "refresh_token": f"{provider}-rt", "expires_in": 3600}
        if provider == "slack":
            out = {"ok": True, "access_token": "xoxb-1", "scope": "chat:write,users:read.email",
                   "team": {"id": "T-ACME", "name": "Acme Slack"}, "bot_user_id": "B1", "app_id": "A1"}
        return out
    for method, pattern, payload in account_fakes:
        fake.json(method, pattern, payload)

    url = client.post(f"/api/integrations/{provider}/connect", json={}, headers=h("alice")).json()["authorize_url"]
    q = _query(url)
    assert url.startswith(prefix) and q["client_id"] == f"{provider}-id"
    assert q["redirect_uri"] == f"http://localhost:5173/integrations/callback/{provider}"
    assert ("code_challenge" in q) is pkce
    r = _callback(client, provider, "alice", q["state"], code="c-9")
    assert "status=connected" in r.headers["location"], r.headers["location"]
    assert seen["form"]["code"] == "c-9" and seen["form"]["grant_type"] == "authorization_code"
    if pkce:
        assert b64url_sha256(seen["form"]["code_verifier"]) == q["code_challenge"]
    if provider == "slack":
        assert seen["auth"].startswith("Basic ") and "client_secret" not in seen["form"]
    else:
        assert seen["form"]["client_secret"] == f"{provider}-secret"
    with session_scope() as s:
        conn = s.exec(select(IntegrationConnection).where(IntegrationConnection.provider == provider)).one()
        assert conn.owner_key == "org" and conn.account_id == account_id and conn.account_label == label
        plain = "xoxb-1" if provider == "slack" else f"{provider}-at"
        assert plain not in conn.access_token_enc
        assert connections._dec(conn, "access", conn.access_token_enc) == plain


# ----------------------------------------------------------------------------------------------- signatures
def test_slack_signature_v0_accept_and_reject():
    raw = b"payload=%7B%7D"
    now = int(time.time())
    import hashlib
    import hmac
    good = "v0=" + hmac.new(b"sec", f"v0:{now}:".encode() + raw, hashlib.sha256).hexdigest()
    assert slack.verify_signature(raw, str(now), good, secret="sec")
    assert not slack.verify_signature(raw + b"x", str(now), good, secret="sec")  # body tampered
    assert not slack.verify_signature(raw, str(now), good, secret="other")
    old = now - 301
    stale = "v0=" + hmac.new(b"sec", f"v0:{old}:".encode() + raw, hashlib.sha256).hexdigest()
    assert not slack.verify_signature(raw, str(old), stale, secret="sec")  # older than five minutes
    assert not slack.verify_signature(raw, None, good, secret="sec")
    assert not slack.verify_signature(raw, str(now), good, secret="")


def _item(s, demo, **kw) -> ActionItem:
    return actions.create(s, extensyv_id=demo["id"], created_by="alice", **({"title": "Send the contract"} | kw))


def test_tracker_webhooks_verify_jira_linear_and_asana(client, demo, fake):
    with session_scope() as s:
        item = _item(s, demo)
        actions.set_external(s, item.id, system="jira", external_id="10001", url=None, status="synced")
    put = client.put("/api/integrations/settings", headers=h("alice"),
                     json={"tracker_provider": "jira", "tracker_target": {"project_key": "OPS"},
                           "webhook_secret": "jira-sec"})
    assert put.status_code == 200
    raw = json.dumps({"webhookEvent": "jira:issue_updated", "issue": {"id": "10001", "fields": {
        "status": {"name": "Done", "statusCategory": {"key": "done"}}}}}).encode()
    url = f"/integrations/webhooks/jira/{ORG}"
    assert client.post(url, content=raw, headers={"X-Hub-Signature": "sha256=" + sign_hex("nope", raw)}).status_code == 401
    assert client.post(url, content=raw).status_code == 401
    assert client.post(f"/integrations/webhooks/jira/no-such-org", content=raw,
                       headers={"X-Hub-Signature": "sha256=" + sign_hex("jira-sec", raw)}).status_code == 404
    r = client.post(url, content=raw, headers={"X-Hub-Signature": "sha256=" + sign_hex("jira-sec", raw)})
    assert r.status_code == 200 and r.json()["updated"] == 1

    # Linear: HMAC of the raw body plus a fresh webhookTimestamp
    client.put("/api/integrations/settings", headers=h("alice"),
               json={"tracker_provider": "linear", "tracker_target": {"team_id": "team-1"}, "webhook_secret": "lin-sec"})
    lurl = f"/integrations/webhooks/linear/{ORG}"
    fresh = json.dumps({"type": "Issue", "action": "update", "data": {"id": "x", "state": {"type": "started"}},
                        "webhookTimestamp": int(time.time() * 1000)}).encode()
    stale = json.dumps({"type": "Issue", "action": "update", "data": {"id": "x"},
                        "webhookTimestamp": int(time.time() * 1000) - 120_000}).encode()
    assert client.post(lurl, content=fresh, headers={"Linear-Signature": sign_hex("lin-sec", fresh)}).status_code == 200
    assert client.post(lurl, content=fresh, headers={"Linear-Signature": sign_hex("bad", fresh)}).status_code == 401
    assert client.post(lurl, content=stale, headers={"Linear-Signature": sign_hex("lin-sec", stale)}).status_code == 401

    # Asana: the handshake secret is only accepted while we register a webhook (one-time nonce in the URL)
    connect("asana", account_id="asana-user")
    client.put("/api/integrations/settings", headers=h("alice"),
               json={"tracker_provider": "asana", "tracker_target": {"project_gid": "proj-1"}})
    aurl = f"/integrations/webhooks/asana/{ORG}"
    assert client.post(aurl, headers={"X-Hook-Secret": "forged"}).status_code == 401

    @fake.on("POST", r"https://app\.asana\.com/api/1\.0/webhooks")
    def register(r):
        target = body(r)["data"]["target"]
        assert body(r)["data"]["resource"] == "proj-1"
        path = target.removeprefix("http://localhost:5173")
        hs = client.post(path, headers={"X-Hook-Secret": "asana-hook-secret"})  # Asana calls back synchronously
        assert hs.status_code == 200 and hs.headers["X-Hook-Secret"] == "asana-hook-secret"
        return {"data": {"gid": "wh-1"}}
    run_jobs()
    with session_scope() as s:
        job = s.exec(select(IntegrationJob).where(IntegrationJob.kind == "asana_webhook")).one()
        assert job.status == "done" and job.result == {"webhook_gid": "wh-1"}
    assert client.post(aurl, headers={"X-Hook-Secret": "again"}).status_code == 401  # nonce is single use
    events = json.dumps({"events": []}).encode()
    assert client.post(aurl, content=events,
                       headers={"X-Hook-Signature": sign_hex("asana-hook-secret", events)}).status_code == 200
    assert client.post(aurl, content=events, headers={"X-Hook-Signature": sign_hex("x", events)}).status_code == 401


def test_bot_framework_jwt_validation_with_fake_jwks(client, people, fake):
    bf = FakeBotFramework(fake)
    act = activity()
    ok = asyncio.run(teams.validator.validate(f"Bearer {bf.token()}", act, {"teams-app"}))
    assert ok["aud"] == "teams-app"

    def rejected(token: str, a: dict | None = None, ids=frozenset({"teams-app"})) -> bool:  # noqa: B008
        try:
            asyncio.run(teams.validator.validate(f"Bearer {token}", a or act, set(ids)))
        except teams.InvalidToken:
            return True
        return False
    assert rejected(bf.token(aud="someone-else"))
    assert rejected(bf.token(iss="https://evil.example"))
    assert rejected(bf.token(exp_in=-600))  # beyond the five-minute clock skew
    assert rejected(bf.token(service_url="https://smba.trafficmanager.net/other/"))
    assert rejected(bf.token(kid="unknown-kid"))
    assert rejected(bf.token(), {**act, "channelId": "webchat"})  # key not endorsed for that channel
    other = FakeBotFramework.__new__(FakeBotFramework)  # a key the JWKS does not publish, same kid
    from cryptography.hazmat.primitives.asymmetric import rsa
    other.key, other.kid = rsa.generate_private_key(public_exponent=65537, key_size=2048), bf.kid
    assert rejected(FakeBotFramework.token(other))
    with pytest.raises(teams.InvalidToken):
        asyncio.run(teams.validator.validate(None, act, {"teams-app"}))
    # the endpoint refuses unsigned activities
    client.post("/api/integrations/teams/connect", json={"tenant_id": "tenant-1"}, headers=h("alice"))
    assert client.post("/integrations/teams/messages", json=act).status_code == 401
    assert client.post("/integrations/teams/messages", json=act,
                       headers={"Authorization": f"Bearer {bf.token(aud='x')}"}).status_code == 401
    assert teams.check_service_url(SERVICE_URL)
    with pytest.raises(Exception):  # noqa: B017
        teams.check_service_url("https://evil.example/")


# ----------------------------------------------------------------------------------------------- task sync
def _jira_fakes(fake):
    base = r"https://api\.atlassian\.com/ex/jira/cloud-1/rest/api/3"
    fake.json("GET", base + r"/user/search", [{"accountId": "acc-bob", "emailAddress": "bob@acme.example"}])
    fake.json("POST", base + r"/issue", {"id": "10001", "key": "OPS-1"}, 201)
    fake.on("PUT", base + r"/issue/10001")(lambda r: __import__("httpx").Response(204))
    fake.json("GET", base + r"/issue/10001", {"key": "OPS-1", "fields": {"status": {
        "name": "To Do", "statusCategory": {"key": "new"}}}})
    cat = lambda k: {"statusCategory": {"key": k}}  # noqa: E731
    fake.json("GET", base + r"/issue/10001/transitions", {"transitions": [
        {"id": "11", "name": "To Do", "to": cat("new")}, {"id": "21", "name": "In Progress", "to": cat("indeterminate")},
        {"id": "41", "name": "Won't do", "to": cat("done")}, {"id": "31", "name": "Done", "to": cat("done")}]})
    fake.on("POST", base + r"/issue/10001/transitions")(lambda r: __import__("httpx").Response(204))


def test_action_items_sync_to_jira_and_back(client, demo, fake):
    _jira_fakes(fake)
    connect("jira", account_id="cloud-1", meta={"site_url": "https://acme.atlassian.net"})
    client.put("/api/integrations/settings", headers=h("alice"),
               json={"tracker_provider": "jira", "tracker_target": {"project_key": "OPS"}, "webhook_secret": "jira-sec"})
    with session_scope() as s:
        proposal = _item(s, demo, title="Agent idea", source="agent", proposed=True)
        item = _item(s, demo, owner_id="bob", detail="Countersigned copy to Acme legal.",
                     due_date=datetime(2026, 12, 1, tzinfo=timezone.utc))
        item_id, proposal_id = item.id, proposal.id
        s.expire_all()
        assert s.get(ActionItem, item_id).sync_status == "pending"
        jobs_q = s.exec(select(IntegrationJob).where(IntegrationJob.kind == "task_sync")).all()
        assert [j.target_id for j in jobs_q] == [item_id]  # proposals wait for a human
    assert run_jobs() == 1
    created = body(fake.find("POST", "/rest/api/3/issue")[0])["fields"]
    assert created["summary"] == "Send the contract" and created["project"] == {"key": "OPS"}
    assert created["issuetype"] == {"name": "Task"} and created["assignee"] == {"accountId": "acc-bob"}
    assert created["duedate"] == "2026-12-01" and created["description"]["type"] == "doc"
    assert f"/extensyvs/{demo['id']}" in json.dumps(created["description"])
    assert not fake.find("POST", "/transitions")  # new issues start in To Do
    with session_scope() as s:
        row = s.get(ActionItem, item_id)
        assert (row.external_system, row.external_id, row.sync_status) == ("jira", "10001", "synced")
        assert row.external_url == "https://acme.atlassian.net/browse/OPS-1"
        assert s.get(ActionItem, proposal_id).external_system is None
        actions.update(s, item_id, "alice", status="cancelled")
    run_jobs()
    assert body(fake.find("POST", "/transitions")[-1]) == {"transition": {"id": "41"}}  # "Won't do", not "Done"
    assert fake.find("PUT", "/rest/api/3/issue/10001")

    # inbound: someone starts the issue in Jira
    raw = json.dumps({"webhookEvent": "jira:issue_updated", "issue": {"id": "10001", "key": "OPS-1", "fields": {
        "status": {"name": "In Progress", "statusCategory": {"key": "indeterminate"}}}}}).encode()
    r = client.post(f"/integrations/webhooks/jira/{ORG}", content=raw,
                    headers={"X-Hub-Signature": "sha256=" + sign_hex("jira-sec", raw)})
    assert r.json()["updated"] == 1
    with session_scope() as s:
        assert s.get(ActionItem, item_id).status == "in_progress"
        assert not s.exec(select(IntegrationJob).where(IntegrationJob.status == "queued")).all()  # not echoed back
        ev = s.exec(select(LedgerEvent).where(LedgerEvent.event_type == "action_item_updated")
                    .order_by(LedgerEvent.seq.desc())).first()
        assert ev.actor_id == "integration:jira" and ev.payload["status"] == "in_progress"


def test_linear_and_asana_sync_both_directions(client, demo, fake):
    import httpx

    @fake.on("POST", r"https://api\.linear\.app/graphql")
    def gql(r):
        b = body(r)
        q, v = b["query"], b["variables"]
        if "team(id" in q:
            return {"data": {"team": {"states": {"nodes": [
                {"id": "s-todo", "type": "unstarted"}, {"id": "s-doing", "type": "started"},
                {"id": "s-done", "type": "completed"}, {"id": "s-cancel", "type": "canceled"}]}}}}
        if "users(" in q:
            assert v["email"] == "bob@acme.example"
            return {"data": {"users": {"nodes": [{"id": "lin-bob"}]}}}
        issue = {"id": "lin-1", "identifier": "ENG-1", "url": "https://linear.app/acme/issue/ENG-1"}
        if "issueCreate" in q:
            assert v["input"]["teamId"] == "team-1"
            return {"data": {"issueCreate": {"success": True, "issue": issue}}}
        return {"data": {"issueUpdate": {"success": True, "issue": issue}}}
    connect("linear", account_id="lin-org")
    with session_scope() as s:
        connections.update_settings(s, ORG, "alice", {"tracker_provider": "linear",
                                                      "tracker_target": {"team_id": "team-1"},
                                                      "webhook_secret": "lin-sec"})
        item = _item(s, demo, owner_id="bob")
    run_jobs()
    create = body(fake.find("POST", "graphql")[-1])["variables"]["input"]
    assert create["stateId"] == "s-todo" and create["assigneeId"] == "lin-bob"
    with session_scope() as s:
        assert s.get(ActionItem, item.id).external_id == "lin-1"
        actions.update(s, item.id, "alice", status="done")
    run_jobs()
    update = body(fake.find("POST", "graphql")[-1])["variables"]
    assert update["id"] == "lin-1" and update["input"]["stateId"] == "s-done"
    raw = json.dumps({"type": "Issue", "action": "update", "data": {"id": "lin-1", "state": {"type": "canceled"}},
                      "webhookTimestamp": int(time.time() * 1000)}).encode()
    assert client.post(f"/integrations/webhooks/linear/{ORG}", content=raw,
                       headers={"Linear-Signature": sign_hex("lin-sec", raw)}).json()["updated"] == 1
    with session_scope() as s:
        assert s.get(ActionItem, item.id).status == "cancelled"

    # Asana: tasks in the project, assignee by e-mail, completed <-> done
    @fake.on("POST", r"https://app\.asana\.com/api/1\.0/tasks")
    def create_task(r):
        d = body(r)["data"]
        assert d["projects"] == ["proj-1"] and d["assignee"] == "bob@acme.example" and d["completed"] is False
        return httpx.Response(201, json={"data": {"gid": "task-1", "permalink_url": "https://app.asana.com/0/1/task-1"}})
    fake.json("GET", r"https://app\.asana\.com/api/1\.0/tasks/task-1", {"data": {"gid": "task-1", "completed": True}})
    connect("asana", account_id="asana-user")
    with session_scope() as s:
        connections.update_settings(s, ORG, "alice", {"tracker_provider": "asana",
                                                      "tracker_target": {"project_gid": "proj-1"}})
        row = connections.org_settings(s, ORG)
        row.meta = {"asana_webhook": {"secret_enc": crypto.encrypt_secret(
            "hook-sec", owner=ORG, purpose="integration:asana-hook-secret"), "gid": "wh-1"}}
        s.add(row)
        s.commit()
        a = _item(s, demo, title="Book the venue", owner_id="bob")
    run_jobs()
    with session_scope() as s:
        assert s.get(ActionItem, a.id).external_url == "https://app.asana.com/0/1/task-1"
        assert s.get(ActionItem, item.id).external_system == "linear"  # the old mirror is left alone
    raw = json.dumps({"events": [{"action": "changed", "resource": {"gid": "task-1", "resource_type": "task"},
                                  "change": {"field": "completed"}}]}).encode()
    r = client.post(f"/integrations/webhooks/asana/{ORG}", content=raw,
                    headers={"X-Hook-Signature": sign_hex("hook-sec", raw)})
    assert r.status_code == 200 and r.json()["updated"] == 1
    with session_scope() as s:
        assert s.get(ActionItem, a.id).status == "done"


def test_sync_failure_is_recorded_on_the_item_and_job(client, demo, fake):
    import httpx
    connect("jira", account_id="cloud-1")
    fake.on("POST", r".*/rest/api/3/issue")(lambda r: httpx.Response(400, json={"errorMessages": ["Project OPS?"]}))
    with session_scope() as s:
        connections.update_settings(s, ORG, "alice", {"tracker_provider": "jira",
                                                      "tracker_target": {"project_key": "OPS"}})
        item = _item(s, demo)
    run_jobs()
    with session_scope() as s:
        assert s.get(ActionItem, item.id).sync_status == "failed"
        job = s.exec(select(IntegrationJob).where(IntegrationJob.kind == "task_sync")).one()
        assert job.status == "failed" and "Project OPS?" in job.last_error
        assert "Project OPS?" in s.exec(select(IntegrationConnection)).one().last_error
    listed = client.get("/api/integrations/jobs", headers=h("alice")).json()
    assert listed[0]["status"] == "failed" and listed[0]["kind"] == "task_sync"
    assert sync.trackers.from_jira({"name": "Won't Do", "statusCategory": {"key": "done"}}) == "cancelled"
