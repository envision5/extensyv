"""Small shared helpers: ids, clocks, a process-wide monotonic sequence."""
from __future__ import annotations

import itertools
import threading
import uuid
from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def to_utc(dt: datetime) -> datetime:
    """Normalise to an aware UTC datetime. Naive values are taken to be UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def iso(dt: datetime | None) -> str | None:
    return to_utc(dt).isoformat().replace("+00:00", "Z") if dt else None


def new_id() -> str:
    return uuid.uuid4().hex


_seq_lock = threading.Lock()
_seq = itertools.count(1)


def seed_sequence(start: int) -> None:
    """Continue after the highest stored sequence number (called at startup)."""
    global _seq
    with _seq_lock:
        _seq = itertools.count(start + 1)


def next_seq() -> int:
    with _seq_lock:
        return next(_seq)
