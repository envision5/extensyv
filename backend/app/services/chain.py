"""Hash chains shared by the decision ledger (per Meenoe) and the security audit log (per organization).

Appends are serialised per chain: a process-local lock plus, on PostgreSQL, a transaction-scoped advisory lock, so
several API and worker replicas can append to the same chain without forking it.
"""
from __future__ import annotations

import hashlib
import json
import threading
from typing import Any

from sqlalchemy import text
from sqlmodel import Session

from ..db import allocate_seq
from ..util import iso

GENESIS = "0" * 64
_local_lock = threading.Lock()


def canonical(fields: dict[str, Any]) -> str:
    return json.dumps(fields, sort_keys=True, separators=(",", ":"), default=str)


def digest(prev: str, fields: dict[str, Any]) -> str:
    return hashlib.sha256((prev + canonical(fields)).encode()).hexdigest()


def clean_payload(payload: dict[str, Any] | None) -> dict[str, Any]:
    """What is hashed is exactly what is stored (JSON round trip)."""
    return json.loads(json.dumps(payload or {}, default=str))


def lock_chain(s: Session, key: str) -> None:
    """Serialise appends to one chain across processes (no-op on SQLite, which has a single writer)."""
    conn = s.connection()
    if conn.dialect.name == "postgresql":
        conn.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": key})


def next_seq(s: Session) -> int:
    return allocate_seq(s.connection())


def ts(value) -> str | None:  # noqa: ANN001
    return iso(value)


local_lock = _local_lock
