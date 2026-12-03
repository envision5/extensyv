"""Envelope encryption (AES-256-GCM).

- A keyring of key-encryption keys (KEKs) comes from DATA_ENCRYPTION_KEYS ("kid:base64key,kid2:base64key"; the first
  is used for new data, the others still decrypt, which is how rotation works: `python -m app.cli rewrap-keys`).
  In production mount it as a secret file, or replace `Keyring` with a KMS client (same two methods).
- Organization secrets (LLM API keys, webhook URLs) are encrypted directly with the active KEK, bound to the owner
  and purpose with associated data so a ciphertext cannot be moved to another organization or field.
- Each person gets a random data key, stored wrapped by the KEK. Free text they write into the append-only ledger
  is sealed with it. Erasure deletes the data key (crypto-shredding): the ledger rows and their hash chain stay
  intact, the text becomes unrecoverable.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import os
import threading
import time
from functools import lru_cache
from typing import Any

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from .config import get_settings

SEALED = "extensyv-sealed-v1"
ERASED = "[erased]"
_DEV_KEY = base64.b64encode(hashlib.sha256(b"extensyv-development-only-key").digest()).decode()


def _b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).decode().rstrip("=")


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


class CryptoError(Exception):
    pass


class Keyring:
    def __init__(self, spec: str):
        self.keys: dict[str, bytes] = {}
        self.active = ""
        for part in [p.strip() for p in spec.split(",") if p.strip()]:
            kid, _, raw = part.partition(":")
            key = base64.b64decode(raw)
            if not kid or len(key) != 32:
                raise CryptoError("DATA_ENCRYPTION_KEYS entries must be kid:base64(32 bytes)")
            self.keys[kid] = key
            self.active = self.active or kid
        if not self.active:
            raise CryptoError("no data encryption key configured")

    def encrypt(self, plaintext: bytes, aad: str) -> str:
        nonce = os.urandom(12)
        ct = AESGCM(self.keys[self.active]).encrypt(nonce, plaintext, aad.encode())
        return f"{self.active}.{_b64(nonce)}.{_b64(ct)}"

    def decrypt(self, token: str, aad: str) -> bytes:
        try:
            kid, nonce, ct = token.split(".")
            return AESGCM(self.keys[kid]).decrypt(_unb64(nonce), _unb64(ct), aad.encode())
        except KeyError as e:
            raise CryptoError(f"unknown key id {e}") from e
        except Exception as e:  # noqa: BLE001 - wrong key, tampering, malformed
            raise CryptoError("decryption failed") from e

    def kid_of(self, token: str) -> str:
        return token.split(".", 1)[0]

    def _mac_key(self, kid: str) -> bytes:
        """A MAC key derived from the data key with a fixed label, so the two uses of one key never mix."""
        return hmac.new(self.keys[kid], b"extensyv-mac-v1", hashlib.sha256).digest()

    def mac(self, data: str) -> str:
        """Keyed MAC, `<kid>.<hex>`; the key id keeps old MACs valid after the keyring rotates."""
        return f"{self.active}.{hmac.new(self._mac_key(self.active), data.encode(), hashlib.sha256).hexdigest()}"

    def check_mac(self, data: str, token: str) -> bool:
        kid, _, given = (token or "").partition(".")
        if kid not in self.keys:
            return False
        want = hmac.new(self._mac_key(kid), data.encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(want, given)


@lru_cache
def keyring() -> Keyring:
    st = get_settings()
    return Keyring(st.data_encryption_keys or f"dev:{_DEV_KEY}")


def reset() -> None:
    keyring.cache_clear()
    _user_keys.clear()


# ----------------------------------------------------------------------------------------------- org secrets
def encrypt_secret(value: str, *, owner: str, purpose: str) -> str:
    return keyring().encrypt(value.encode(), f"{purpose}:{owner}")


def decrypt_secret(token: str, *, owner: str, purpose: str) -> str:
    return keyring().decrypt(token, f"{purpose}:{owner}").decode()


# ----------------------------------------------------------------------------------------------- per-person keys
_user_keys: dict[str, tuple[float, bytes | None]] = {}
_lock = threading.Lock()
CACHE_SECONDS = 30.0  # other replicas see an erasure within this window


def _load_user_key(user_id: str, create: bool) -> bytes | None:
    from .db import session_scope
    from .models import UserKey

    now = time.monotonic()
    with _lock:
        hit = _user_keys.get(user_id)
        if hit and now - hit[0] < CACHE_SECONDS and (hit[1] is not None or not create):
            return hit[1]
    with session_scope() as s:
        row = s.get(UserKey, user_id)
        if row is None and create:
            key = os.urandom(32)
            row = UserKey(user_id=user_id, wrapped_key=keyring().encrypt(key, f"user-key:{user_id}"))
            s.add(row)
            try:
                s.commit()
            except Exception:  # noqa: BLE001 - created concurrently by another process
                s.rollback()
                row = s.get(UserKey, user_id)
        key = keyring().decrypt(row.wrapped_key, f"user-key:{user_id}") if row else None
    with _lock:
        _user_keys[user_id] = (now, key)
    return key


def forget_user(user_id: str) -> None:
    with _lock:
        _user_keys.pop(user_id, None)


def seal(user_id: str, text: str | None) -> Any:
    """Encrypt a person's free text for an immutable record. Empty values stay as they are."""
    if not text:
        return text
    key = _load_user_key(user_id, create=True)
    nonce = os.urandom(12)
    ct = AESGCM(key).encrypt(nonce, text.encode(), f"{SEALED}:{user_id}".encode())
    return {"$sealed": SEALED, "by": user_id, "ct": _b64(nonce + ct)}


def is_sealed(value: Any) -> bool:
    return isinstance(value, dict) and value.get("$sealed") == SEALED


def open_sealed(value: Any) -> Any:
    if not is_sealed(value):
        return value
    key = _load_user_key(value["by"], create=False)
    if key is None:
        return ERASED
    raw = _unb64(value["ct"])
    try:
        return AESGCM(key).decrypt(raw[:12], raw[12:], f"{SEALED}:{value['by']}".encode()).decode()
    except Exception:  # noqa: BLE001
        return ERASED


def reveal(payload: Any) -> Any:
    """A copy of `payload` with every sealed value opened (or replaced by "[erased]")."""
    if is_sealed(payload):
        return open_sealed(payload)
    if isinstance(payload, dict):
        return {k: reveal(v) for k, v in payload.items()}
    if isinstance(payload, list):
        return [reveal(v) for v in payload]
    return payload
