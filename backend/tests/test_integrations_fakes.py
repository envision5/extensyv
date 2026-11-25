"""Fake provider APIs behind httpx.MockTransport, and helpers shared by the integration tests (no tests here)."""
from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import json
import re
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.config import get_settings
from app.db import session_scope
from app.integrations import connections, jobs, teams
from app.integrations import http as ihttp
from app.models import ORG_OWNER, IntegrationConnection

ORG = "acme-org"
CREDS: dict[str, str] = {f"{p}_client_{k}": f"{p}-{k}" for p in ("jira", "linear", "asana", "google", "microsoft",
                                                                 "slack") for k in ("id", "secret")}
CREDS.update(slack_signing_secret="slack-signing-secret", teams_app_id="teams-app", teams_app_password="teams-pass")
SERVICE_URL = "https://smba.trafficmanager.net/emea/"


class Fake:
    """Routes requests by method and URL (without query) to handlers; records every request."""

    def __init__(self) -> None:
        self.calls: list[httpx.Request] = []
        self.routes: list[tuple[str, re.Pattern[str], Callable[[httpx.Request], Any]]] = []

    def on(self, method: str, pattern: str) -> Callable:
        def deco(fn: Callable[[httpx.Request], Any]) -> Callable:
            self.routes.insert(0, (method, re.compile(pattern), fn))
            return fn
        return deco

    def json(self, method: str, pattern: str, body: Any, status: int = 200) -> None:
        self.on(method, pattern)(lambda r: httpx.Response(status, json=body))

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        url = str(request.url).split("?")[0]
        for method, pattern, fn in self.routes:
            if method == request.method and pattern.fullmatch(url):
                out = fn(request)
                return out if isinstance(out, httpx.Response) else httpx.Response(200, json=out)
        return httpx.Response(404, json={"error": f"no fake for {request.method} {url}"})

    def find(self, method: str, part: str) -> list[httpx.Request]:
        return [r for r in self.calls if r.method == method and part in str(r.url)]


def body(r: httpx.Request) -> Any:
    return json.loads(r.content)


def form(r: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(r.content.decode()).items()}


@pytest.fixture
def fake(client, monkeypatch) -> Fake:
    st = get_settings()
    for k, v in CREDS.items():
        monkeypatch.setattr(st, k, v)
    f = Fake()
    monkeypatch.setattr(ihttp, "client_factory", lambda: httpx.AsyncClient(transport=httpx.MockTransport(f.handler)))

    async def scheduler_paused(limit: int = 25) -> int:  # tests deliver with run_jobs(), after the fakes exist
        return 0
    monkeypatch.setattr(jobs, "deliver_pending", scheduler_paused)
    teams.validator.reset()
    teams._tokens.clear()
    return f


def connect(provider: str, owner_key: str = ORG_OWNER, *, account_id: str | None = None,
            meta: dict | None = None, access: str = "access-1", refresh: str | None = None,
            expires_at=None, label: str = "") -> str:  # noqa: ANN001
    with session_scope() as s:
        conn = IntegrationConnection(org_id=ORG, provider=provider, owner_key=owner_key,
                                     user_id=None if owner_key == ORG_OWNER else owner_key, account_id=account_id,
                                     account_label=label or provider, meta=meta or {}, created_by="alice",
                                     expires_at=expires_at)
        conn.access_token_enc = connections._enc(conn, "access", access)
        conn.refresh_token_enc = connections._enc(conn, "refresh", refresh)
        s.add(conn)
        s.commit()
        return conn.id


_deliver_pending = jobs.deliver_pending  # the real one; the `fake` fixture pauses the scheduler's copy


def run_jobs() -> int:
    return asyncio.run(_deliver_pending())


def sign_hex(secret: str, raw: bytes) -> str:
    return hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()


def slack_headers(raw: bytes, ts: int | None = None, secret: str = "slack-signing-secret") -> dict[str, str]:
    ts = ts or int(time.time())
    sig = "v0=" + hmac.new(secret.encode(), f"v0:{ts}:".encode() + raw, hashlib.sha256).hexdigest()
    return {"X-Slack-Request-Timestamp": str(ts), "X-Slack-Signature": sig,
            "Content-Type": "application/x-www-form-urlencoded"}


def b64url_sha256(value: str) -> str:
    return base64.urlsafe_b64encode(hashlib.sha256(value.encode()).digest()).decode().rstrip("=")


# ----------------------------------------------------------------------------------------------- Bot Framework
class FakeBotFramework:
    """An RSA signing key published through fake OpenID metadata + JWKS, as login.botframework.com does."""

    def __init__(self, fake: Fake, kid: str = "bf-key-1", endorsements: list[str] | None = None):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = kid
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        jwk.update(kid=kid, use="sig", endorsements=endorsements or ["msteams"])
        fake.json("GET", re.escape(get_settings().teams_openid_url),
                  {"issuer": "https://api.botframework.com",
                   "jwks_uri": "https://login.botframework.com/v1/.well-known/keys"})
        fake.json("GET", re.escape("https://login.botframework.com/v1/.well-known/keys"), {"keys": [jwk]})
        fake.json("POST", r"https://login\.microsoftonline\.com/[^/]+/oauth2/v2\.0/token",
                  {"access_token": "bot-token", "expires_in": 3600, "token_type": "Bearer"})

    def token(self, *, aud: str = "teams-app", iss: str = "https://api.botframework.com",
              service_url: str = SERVICE_URL, exp_in: int = 300, kid: str | None = None) -> str:
        now = int(time.time())
        pem = self.key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                     serialization.NoEncryption())
        return jwt.encode({"iss": iss, "aud": aud, "exp": now + exp_in, "nbf": now - 5, "serviceurl": service_url},
                          pem, algorithm="RS256", headers={"kid": kid or self.kid})


def activity(kind: str = "message", *, user: str = "alice", tenant: str = "tenant-1", name: str | None = None,
             value: dict | None = None) -> dict[str, Any]:
    a: dict[str, Any] = {"type": kind, "id": f"act-{time.time_ns()}", "channelId": "msteams", "serviceUrl": SERVICE_URL,
                         "from": {"id": f"29:{user}", "aadObjectId": f"aad-{user}", "name": user},
                         "recipient": {"id": "28:teams-app"},
                         "conversation": {"id": f"a:conv-{user}", "conversationType": "personal", "tenantId": tenant},
                         "channelData": {"tenant": {"id": tenant}}}
    if name:
        a["name"] = name
    if value is not None:
        a["value"] = value
    return a
