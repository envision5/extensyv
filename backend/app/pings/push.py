"""Web push without a dependency: VAPID (RFC 8292) and message encryption (RFC 8291, aes128gcm per RFC 8188).
`send` encrypts a small JSON payload for one browser subscription and posts it to the push service. The payload only
ever holds a title and a path: the push service sees ciphertext, and what the phone shows is a title and a link."""
from __future__ import annotations
import base64
import json
import os
import struct
import time
from collections.abc import Callable
from typing import Any
from urllib.parse import urlparse
import httpx
import jwt
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from ..config import Settings
http_factory: Callable[[], httpx.AsyncClient] | None = None  # tests replace this
RECORD_SIZE = 4096
def b64u(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()
def unb64u(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
def generate_vapid_keys() -> tuple[str, str]:
    """(private, public) as base64url: a 32-byte scalar and a 65-byte uncompressed point."""
    key = ec.generate_private_key(ec.SECP256R1())
    private = key.private_numbers().private_value.to_bytes(32, "big")
    public = key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    return b64u(private), b64u(public)
def _vapid_key(st: Settings) -> ec.EllipticCurvePrivateKey:
    return ec.derive_private_key(int.from_bytes(unb64u(st.vapid_private_key), "big"), ec.SECP256R1())
def vapid_header(endpoint: str, st: Settings, now: float | None = None) -> str:
    u = urlparse(endpoint)
    claims = {"aud": f"{u.scheme}://{u.netloc}", "exp": int((now or time.time()) + 12 * 3600), "sub": st.vapid_subject}
    token = jwt.encode(claims, _vapid_key(st), algorithm="ES256")
    return f"vapid t={token}, k={st.vapid_public_key}"
def encrypt(payload: bytes, p256dh: str, auth: str, *, salt: bytes | None = None,
            ephemeral: ec.EllipticCurvePrivateKey | None = None) -> bytes:
    """RFC 8291 section 3 with a single aes128gcm record (RFC 8188). `salt` and `ephemeral` are for tests."""
    ua_public = unb64u(p256dh)
    auth_secret = unb64u(auth)
    as_key = ephemeral or ec.generate_private_key(ec.SECP256R1())
    as_public = as_key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    shared = as_key.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_public))
    ikm = HKDF(hashes.SHA256(), 32, auth_secret, b"WebPush: info\x00" + ua_public + as_public).derive(shared)
    salt = salt or os.urandom(16)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\x00").derive(ikm)
    plaintext = payload + b"\x02"  # the last record's delimiter
    if len(plaintext) > RECORD_SIZE - 17:
        raise ValueError("push payload too large")
    header = salt + struct.pack(">I", RECORD_SIZE) + bytes([len(as_public)]) + as_public
    return header + AESGCM(cek).encrypt(nonce, plaintext, None)
async def send(subscription: dict[str, Any], payload: dict[str, Any], st: Settings, *, urgency: str = "normal") -> int:
    """Post one notification. Returns the push service's HTTP status (201 accepted; 404 or 410 means the subscription
    is gone)."""
    body = encrypt(json.dumps(payload, separators=(",", ":")).encode(), subscription["keys"]["p256dh"],
                   subscription["keys"]["auth"])
    headers = {"Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": "3600",
               "Urgency": "high" if urgency == "high" else "normal",
               "Authorization": vapid_header(subscription["endpoint"], st)}
    async with (http_factory() if http_factory else httpx.AsyncClient(timeout=15, follow_redirects=False)) as http:
        r = await http.post(subscription["endpoint"], content=body, headers=headers)
    return r.status_code
