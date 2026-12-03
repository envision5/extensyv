"""Microsoft Teams through the Bot Framework: validation of the channel's JWT (OpenID metadata + JWKS, PyJWT), bot
access tokens, proactive messages, roster lookups and the Adaptive Cards (Action.Execute) for cards and check-ins.
"""
from __future__ import annotations

import time
from typing import Any
from urllib.parse import quote, urlparse

import jwt

from ..config import get_settings
from .http import ProviderError, call

CLOCK_SKEW = 300
JWKS_TTL = 24 * 3600
ADAPTIVE = "application/vnd.microsoft.card.adaptive"


class InvalidToken(Exception):
    pass


# ----------------------------------------------------------------------------------------------- inbound JWT
class Validator:
    """Validates the bearer token the Bot Framework channel sends with every activity."""

    def __init__(self) -> None:
        self._keys: dict[str, dict[str, Any]] = {}
        self._fetched = 0.0

    def reset(self) -> None:
        self._keys, self._fetched = {}, 0.0

    async def _refresh(self) -> None:
        meta = await call("teams", "GET", get_settings().teams_openid_url)
        jwks = await call("teams", "GET", meta["jwks_uri"])
        self._keys = {k["kid"]: k for k in jwks.get("keys", []) if k.get("kid")}
        self._fetched = time.time()

    async def key(self, kid: str) -> dict[str, Any]:
        if not self._keys or time.time() - self._fetched > JWKS_TTL or (
                kid not in self._keys and time.time() - self._fetched > 60):  # new key: at most once a minute
            await self._refresh()
        if kid not in self._keys:
            raise InvalidToken("unknown signing key")
        return self._keys[kid]

    async def validate(self, authorization: str | None, activity: dict[str, Any], app_ids: set[str]) -> dict[str, Any]:
        if not authorization or not authorization.lower().startswith("bearer "):
            raise InvalidToken("missing bearer token")
        token = authorization[7:].strip()
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as e:
            raise InvalidToken("malformed token") from e
        if header.get("alg") != "RS256" or not header.get("kid"):
            raise InvalidToken("unexpected token algorithm")
        jwk = await self.key(header["kid"])
        endorsements = jwk.get("endorsements")
        if endorsements is not None and activity.get("channelId") not in endorsements:
            raise InvalidToken("signing key is not endorsed for this channel")
        try:
            claims = jwt.decode(token, jwt.PyJWK(jwk).key, algorithms=["RS256"], audience=sorted(app_ids),
                                issuer=get_settings().teams_issuer, leeway=CLOCK_SKEW,
                                options={"require": ["exp", "iss", "aud"]})
        except jwt.PyJWTError as e:
            raise InvalidToken(f"token rejected: {type(e).__name__}") from e
        claimed = (claims.get("serviceurl") or claims.get("serviceUrl") or "").rstrip("/")
        if not claimed or claimed != (activity.get("serviceUrl") or "").rstrip("/"):
            raise InvalidToken("serviceUrl does not match the token")
        return claims


validator = Validator()


def check_service_url(url: str) -> str:
    """Only Microsoft's connector hosts: the activity's serviceUrl is where we send the bot's token."""
    u = urlparse(url or "")
    host = (u.hostname or "").lower()
    allowed = [h.strip().lower() for h in get_settings().teams_service_hosts.split(",") if h.strip()]
    if u.scheme != "https" or not any(host == h.lstrip(".") or (h.startswith(".") and host.endswith(h))
                                      for h in allowed):
        raise ProviderError("teams", "untrusted serviceUrl", 400)
    return url.rstrip("/")


# ----------------------------------------------------------------------------------------------- bot token
_tokens: dict[tuple[str, str], tuple[float, str]] = {}


async def bot_token(app_id: str, password: str, tenant: str | None = None) -> str:
    st = get_settings()
    tenant = tenant or st.teams_app_tenant or "botframework.com"
    hit = _tokens.get((app_id, tenant))
    if hit and hit[0] > time.time() + 300:
        return hit[1]
    body = await call("teams", "POST", f"{st.microsoft_login_url}/{tenant}/oauth2/v2.0/token",
                      data={"grant_type": "client_credentials", "client_id": app_id, "client_secret": password,
                            "scope": "https://api.botframework.com/.default"})
    token = body["access_token"]
    _tokens[(app_id, tenant)] = (time.time() + int(body.get("expires_in", 3600)), token)
    return token


async def get_member(token: str, service_url: str, conversation_id: str, member_id: str) -> dict[str, Any]:
    base = check_service_url(service_url)
    return await call("teams", "GET", f"{base}/v3/conversations/{quote(conversation_id, safe='')}/members/"
                                      f"{quote(member_id, safe='')}", token=token)


def _message(card: dict[str, Any]) -> dict[str, Any]:
    return {"type": "message", "attachments": [{"contentType": ADAPTIVE, "content": card}]}


async def send_card(token: str, service_url: str, conversation_id: str, card: dict[str, Any]) -> str:
    base = check_service_url(service_url)
    body = await call("teams", "POST", f"{base}/v3/conversations/{quote(conversation_id, safe='')}/activities",
                      token=token, json=_message(card))
    return body.get("id", "")


async def update_card(token: str, service_url: str, conversation_id: str, activity_id: str,
                      card: dict[str, Any]) -> None:
    base = check_service_url(service_url)
    await call("teams", "PUT", f"{base}/v3/conversations/{quote(conversation_id, safe='')}/activities/"
                               f"{quote(activity_id, safe='')}", token=token,
               json={**_message(card), "id": activity_id})


async def create_personal_conversation(token: str, service_url: str, tenant_id: str, aad_object_id: str,
                                       app_id: str) -> str:
    base = check_service_url(service_url)
    body = await call("teams", "POST", f"{base}/v3/conversations", token=token,
                      json={"isGroup": False, "bot": {"id": f"28:{app_id}"}, "members": [{"id": aad_object_id}],
                            "tenantId": tenant_id, "channelData": {"tenant": {"id": tenant_id}}})
    return body["id"]


# ----------------------------------------------------------------------------------------------- Adaptive Cards
def _tb(text: str, **kw: Any) -> dict[str, Any]:
    return {"type": "TextBlock", "text": text or "", "wrap": True, **kw}


def card_adaptive(view: dict[str, Any], link: str, outcome: str | None = None) -> dict[str, Any]:
    """The decision card. Approve buttons of blocked options are shown disabled with the reasons."""
    p = view["payload"]
    body: list[dict[str, Any]] = [
        _tb(f"Decision needed: {view['decision_title']}", weight="Bolder", size="Medium"),
        _tb(view.get("extensyv_title", ""), isSubtle=True, spacing="None"),
        _tb("Summary", weight="Bolder"), _tb(p.get("summary", "")),
        _tb("Recommendation", weight="Bolder"), _tb(p.get("recommendation", "")),
        _tb("Strongest objection", weight="Bolder"), _tb(p.get("strongest_objection", "")),
    ]
    actions: list[dict[str, Any]] = []
    if outcome or view["status"] != "pending":
        body.append(_tb(outcome or f"This card is {view['status']}.", color="Good", weight="Bolder"))
    else:
        for opt in p.get("options", []):
            if opt.get("id") != "approve" or not opt.get("option_id"):
                continue
            reasons = view.get("blockers", {}).get(opt["option_id"]) or []
            if reasons:
                body.append(_tb(f"{opt['label']} cannot be approved yet: " + "; ".join(reasons), color="Attention"))
            actions.append({"type": "Action.Execute", "title": opt["label"][:80], "verb": "approve",
                            "style": "positive", "isEnabled": not reasons,
                            "data": {"card_id": view["id"], "option_id": opt["option_id"]}})
        body.append({"type": "Input.Text", "id": "note", "isMultiline": True, "maxLength": 2000,
                     "placeholder": "Why do you object? (needed for Object)"})
        actions.append({"type": "Action.Execute", "title": "Object", "verb": "object",
                        "data": {"card_id": view["id"]}})
    actions.append({"type": "Action.OpenUrl", "title": "Open in Extensyv", "url": link})
    return {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.5",
            "body": body, "actions": actions}


def checkin_adaptive(checkin_id: str, question: str, link: str, answered: str | None = None) -> dict[str, Any]:
    body: list[dict[str, Any]] = [_tb("Check-in", weight="Bolder"), _tb(question)]
    actions: list[dict[str, Any]] = []
    if answered is not None:
        body.append(_tb(f"Your answer: {answered}", isSubtle=True))
    else:
        body.append({"type": "Input.Text", "id": "answer", "isMultiline": True, "maxLength": 2000,
                     "placeholder": "Your answer", "isRequired": True, "errorMessage": "Type an answer"})
        actions.append({"type": "Action.Execute", "title": "Send answer", "verb": "checkin_answer",
                        "data": {"checkin_id": checkin_id}})
    actions.append({"type": "Action.OpenUrl", "title": "Open in Extensyv", "url": link})
    return {"$schema": "http://adaptivecards.io/schemas/adaptive-card.json", "type": "AdaptiveCard", "version": "1.5",
            "body": body, "actions": actions}


def invoke_card(card: dict[str, Any]) -> dict[str, Any]:
    return {"statusCode": 200, "type": ADAPTIVE, "value": card}


def invoke_message(text: str) -> dict[str, Any]:
    return {"statusCode": 200, "type": "application/vnd.microsoft.activity.message", "value": text}
