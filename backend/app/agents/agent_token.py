"""Short-lived tokens that scope one advocate agent's tool calls to its principal, decision and organization.

Stateless (HMAC-SHA256), so the API process can verify tokens minted by a worker. The signing key is derived from
the active data encryption key; rotating that key invalidates outstanding agent tokens, which only live for one run.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from dataclasses import dataclass

from .. import crypto

PREFIX = "magt1"


@dataclass(frozen=True)
class AgentScope:
    org_id: str
    extensyv_id: str
    decision_id: str
    user_id: str  # the principal this agent represents
    expires: int


def _key(kid: str) -> bytes:
    return hashlib.sha256(b"extensyv-agent-token|" + crypto.keyring().keys[kid]).digest()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def mint(org_id: str, extensyv_id: str, decision_id: str, user_id: str, ttl_seconds: int = 3600) -> str:
    ring = crypto.keyring()
    body = _b64(json.dumps({"o": org_id, "m": extensyv_id, "d": decision_id, "u": user_id,
                            "x": int(time.time()) + ttl_seconds}, separators=(",", ":")).encode())
    sig = _b64(hmac.new(_key(ring.active), f"{PREFIX}.{ring.active}.{body}".encode(), hashlib.sha256).digest())
    return f"{PREFIX}.{ring.active}.{body}.{sig}"


def verify(token: str | None) -> AgentScope | None:
    """The scope a token grants, or None when it is malformed, forged, signed with an unknown key, or expired."""
    try:
        prefix, kid, body, sig = (token or "").split(".")
        if prefix != PREFIX or kid not in crypto.keyring().keys:
            return None
        expected = _b64(hmac.new(_key(kid), f"{prefix}.{kid}.{body}".encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(expected, sig):
            return None
        data = json.loads(_unb64(body))
    except (ValueError, KeyError, json.JSONDecodeError):
        return None
    if int(data["x"]) < time.time():
        return None
    return AgentScope(data["o"], data["m"], data["d"], data["u"], int(data["x"]))
