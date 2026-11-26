"""Small shared helpers: ids, clocks, hashing."""
from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import uuid
from datetime import datetime, timedelta, timezone

_clock_lock = threading.Lock()
_last_stamp: datetime | None = None


def utcnow() -> datetime:
    """The wall clock, but never repeating itself.

    The order of things is carried by `created_at`: the steps of a flow, the events of a ledger,
    the rows of every "what happened first" list. A clock that hands out the same reading twice
    makes that order ambiguous, and the database then decides it: SQLite happens to keep the rows
    in the order they were written, PostgreSQL does not, and the same code shows its steps in a
    different order on one database than on the other. The system clock here resolves in whole
    milliseconds, so two rows written together really do share a reading.

    So every reading is strictly greater than the one before it. The drift stays in the
    microseconds, and `created_at` becomes a reliable order again.
    """
    global _last_stamp
    with _clock_lock:
        now = datetime.now(timezone.utc)
        if _last_stamp is not None and now <= _last_stamp:
            now = _last_stamp + timedelta(microseconds=1)
        _last_stamp = now
        return now


def to_utc(dt: datetime) -> datetime:
    """Normalise to an aware UTC datetime. Naive values are taken to be UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iso(dt: datetime | None) -> str | None:
    return to_utc(dt).isoformat().replace("+00:00", "Z") if dt else None


def new_id() -> str:
    return uuid.uuid4().hex


def random_token(nbytes: int = 32) -> str:
    return secrets.token_urlsafe(nbytes)


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def same(a: str | None, b: str | None) -> bool:
    """Constant-time string comparison."""
    return bool(a) and bool(b) and hmac.compare_digest(a.encode(), b.encode())  # type: ignore[union-attr]
