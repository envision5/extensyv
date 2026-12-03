"""Crypto-shredding, per-organization LLM providers, outbound URL protection, Slack/Teams/generic webhooks."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json

import httpx
import pytest
from sqlmodel import select

from app import crypto
from app.db import session_scope
from app.models import LedgerEvent, OrgLlmConfig, Webhook, WebhookDelivery
from app.services import llm_config, webhooks
from tests.conftest import h, lock_everyone_and_start, wait_card, wait_for


# ----------------------------------------------------------------------------------------------- crypto-shredding
def test_erasure_crypto_shreds_ledger_text_and_keeps_the_chain(client, demo):
    mid, did = demo["id"], demo["decisions"]["Acme renewal"]["id"]
    secret = "privileged: we may sue Acme"
    assert client.post(f"/api/decisions/{did}/signoffs", headers=h("carol"),
                       json={"role": "legal", "note": secret}).status_code == 201
    with session_scope() as s:
        raw = s.exec(select(LedgerEvent).where(LedgerEvent.event_type == "signoff_recorded")).one().payload
    assert secret not in json.dumps(raw) and crypto.is_sealed(raw["note"])  # stored encrypted
    shown = [e for e in client.get(f"/api/extensyvs/{mid}/ledger", headers=h("alice")).json()
             if e["event_type"] == "signoff_recorded"][0]
    assert shown["payload"]["note"] == secret  # readable while the person exists

    assert client.post("/api/org/members/carol/erase", headers=h("alice")).status_code == 200
    shown = [e for e in client.get(f"/api/extensyvs/{mid}/ledger", headers=h("alice")).json()
             if e["event_type"] == "signoff_recorded"][0]
    assert shown["payload"]["note"] == crypto.ERASED
    assert client.get(f"/api/extensyvs/{mid}/ledger/verify", headers=h("alice")).json()["ok"]
    exported = client.get(f"/api/extensyvs/{mid}/ledger/export", headers=h("alice")).json()
    assert secret not in json.dumps(exported)


def test_key_rotation_rewraps_without_losing_data(client, demo, monkeypatch):
    did = demo["decisions"]["Acme renewal"]["id"]
    first = "k1:" + base64.b64encode(hashlib.sha256(b"one").digest()).decode()
    second = "k2:" + base64.b64encode(hashlib.sha256(b"two").digest()).decode()
    from app.config import get_settings
    st = get_settings()
    monkeypatch.setattr(st, "data_encryption_keys", first)
    crypto.reset()
    client.post(f"/api/decisions/{did}/messages", headers=h("alice"), json={"content": "sealed with k1"})
    monkeypatch.setattr(st, "data_encryption_keys", f"{second},{first}")
    crypto.reset()
    from app.cli import rewrap_keys
    rewrap_keys(None)
    monkeypatch.setattr(st, "data_encryption_keys", second)  # the old key is gone
    crypto.reset()
    contents = [e["payload"].get("content") for e in client.get(f"/api/extensyvs/{demo['id']}/ledger",
                                                                 headers=h("alice")).json()
                if e["event_type"] == "human_intervention"]
    assert "sealed with k1" in contents


# ----------------------------------------------------------------------------------------------- outbound URLs
@pytest.mark.parametrize("url", ["http://example.com/v1", "https://127.0.0.1/v1", "https://169.254.169.254/latest",
                                 "https://[::1]/v1", "https://user:pw@example.com/v1", "https://10.0.0.8/v1"])
def test_tenant_configured_urls_cannot_reach_internal_addresses(client, people, url):
    r = client.put("/api/org/llm", headers=h("alice"), json={"provider": "openai", "base_url": url, "model": "m"})
    assert r.status_code == 422, (url, r.text)
    r = client.post("/api/org/webhooks", headers=h("alice"), json={"kind": "generic", "url": url})
    assert r.status_code == 422


def test_slack_and_teams_webhooks_must_point_at_their_services(client, people):
    r = client.post("/api/org/webhooks", headers=h("alice"),
                    json={"kind": "slack", "url": "https://hooks.internal.test/x"})
    assert r.status_code == 201  # operator allow-list
    for kind in ("slack", "teams"):
        r = client.post("/api/org/webhooks", headers=h("alice"), json={"kind": kind, "url": "https://8.8.8.8/x"})
        assert r.status_code == 422


# ----------------------------------------------------------------------------------------------- own LLM
def test_an_organization_can_bring_its_own_model_provider(client, demo):
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "not json"}}],
                                         "usage": {"prompt_tokens": 11, "completion_tokens": 3}})
    llm_config.http_factory = lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler))
    try:
        r = client.put("/api/org/llm", headers=h("alice"), json={
            "provider": "openai", "base_url": "https://llm.internal.test/v1", "model": "acme-model",
            "api_key": "sk-acme-secret"})
        assert r.status_code == 200 and r.json()["has_api_key"] and "api_key" not in r.json()
        assert "sk-acme-secret" not in json.dumps(client.get("/api/org/llm", headers=h("alice")).json())
        with session_scope() as s:
            assert "sk-acme-secret" not in s.get(OrgLlmConfig, "acme-org").api_key_enc
        assert client.get("/api/org/llm", headers=h("bob")).status_code == 403

        lock_everyone_and_start(client, demo["id"])
        wait_for(lambda: calls, what="a call to the organization's endpoint")
        assert calls[0].url.host == "llm.internal.test"
        assert calls[0].headers["authorization"] == "Bearer sk-acme-secret"
        assert json.loads(calls[0].content)["model"] == "acme-model"
        months = client.get("/api/org/usage", headers=h("alice")).json()["months"]
        assert wait_for(lambda: client.get("/api/org/usage", headers=h("alice")).json()["months"][0]["prompt_tokens"])
        _ = months
        events = [e["event_type"] for e in client.get("/api/org/audit", headers=h("alice")).json()]
        assert "llm_provider_changed" in events
    finally:
        llm_config.http_factory = None


# ----------------------------------------------------------------------------------------------- webhooks
def test_signed_webhooks_are_delivered_for_decision_events(client, demo):
    received: list[httpx.Request] = []
    webhooks.http_factory = lambda: httpx.AsyncClient(transport=httpx.MockTransport(
        lambda req: received.append(req) or httpx.Response(204)))
    try:
        r = client.post("/api/org/webhooks", headers=h("alice"), json={
            "kind": "generic", "name": "SIEM", "url": "https://hooks.internal.test/extensyv",
            "events": ["card_created", "extensyv_started"]})
        assert r.status_code == 201
        hook = r.json()
        secret = hook["signing_secret"]
        assert "hooks.internal.test" in hook["url_hint"] and "/extensyv" not in hook["url_hint"]
        listed = client.get("/api/org/webhooks", headers=h("alice")).json()["webhooks"]
        assert "signing_secret" not in listed[0]

        lock_everyone_and_start(client, demo["id"])
        wait_card(client, "alice", demo["decisions"]["Acme renewal"]["id"])

        def delivered():
            asyncio.run(webhooks.deliver_pending())
            return {json.loads(x.content)["event"] for x in received} >= {"card_created", "extensyv_started"}
        wait_for(delivered, what="webhook deliveries")
        req = received[0]
        ts, sig = (p.split("=", 1)[1] for p in req.headers["x-extensyv-signature"].split(","))
        expected = hmac.new(secret.encode(), ts.encode() + b"." + req.content, hashlib.sha256).hexdigest()
        assert sig == expected
        body = json.loads(req.content)
        assert body["url"].startswith("http://localhost:5173/") and "mandate" not in json.dumps(body).lower()
        deliveries = client.get(f"/api/org/webhooks/{hook['id']}/deliveries", headers=h("alice")).json()
        assert deliveries and all(d["status"] == "sent" for d in deliveries)
    finally:
        webhooks.http_factory = None


def test_failed_deliveries_are_retried_then_given_up(client, people):
    webhooks.http_factory = lambda: httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    try:
        hook = client.post("/api/org/webhooks", headers=h("alice"),
                           json={"kind": "generic", "url": "https://hooks.internal.test/x"}).json()
        assert client.post(f"/api/org/webhooks/{hook['id']}/test", headers=h("alice")).json()["queued"] == 1
        def given_up():  # the app's own scheduler may be delivering at the same time
            asyncio.run(webhooks.deliver_pending())
            with session_scope() as s:
                d = s.exec(select(WebhookDelivery)).one()
            return d if d.status == "failed" else None
        d = wait_for(given_up, what="the delivery to be given up")
        assert d.attempts == webhooks.MAX_ATTEMPTS and d.last_error == "HTTP 500"
    finally:
        webhooks.http_factory = None


def test_slack_and_teams_message_formats():
    d = WebhookDelivery(org_id="o", webhook_id="w", event="card_created",
                        payload={"title": "Decision needed: Acme", "text": "Card waiting", "url": "https://x/inbox"})
    slack, _ = webhooks.render(Webhook(org_id="o", kind="slack", name="s", url_enc="", url_hint="", created_by="u"),
                               d, None)
    assert json.loads(slack) == {"text": "*Decision needed: Acme*\nCard waiting\n<https://x/inbox|Open in Extensyv>"}
    teams, headers = webhooks.render(Webhook(org_id="o", kind="teams", name="t", url_enc="", url_hint="",
                                             created_by="u"), d, None)
    card = json.loads(teams)["attachments"][0]
    assert card["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert card["content"]["actions"][0]["url"] == "https://x/inbox" and "x-extensyv-signature" not in headers
