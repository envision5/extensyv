"""Hash chains shared by the decision ledger (per Extensyv) and the security audit log (per organization).

Appends are serialised per chain: a process-local lock plus, on PostgreSQL, a transaction-scoped advisory lock, so
several API and worker replicas can append to the same chain without forking it.
"""
from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable
from typing import Any

from sqlalchemy import text
from sqlmodel import Session, func, select

from ..crypto import keyring
from ..db import allocate_seq
from ..models import ChainHead
from ..util import iso, utcnow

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


REGISTRY_GRACE_SECONDS = 120  # an Extensyv is committed a moment before its first ledger and audit events


class ChainUnanchored(RuntimeError):
    """An append was refused because the chain has events but no recorded head."""


def _head_data(key: str, length: int, head: str) -> str:
    return f"{key}|{length}|{head}"


def _read_head(s: Session, key: str) -> ChainHead | None:
    return s.exec(select(ChainHead).where(ChainHead.chain_key == key).execution_options(populate_existing=True)).first()


def advance_head(s: Session, key: str, org_id: str, head: str, count_existing: Callable[[], int]) -> None:
    """Record the new head of a chain in the transaction that appends the event. Call it under `lock_chain`, before
    the event is added to the session. A chain that has events but no recorded head is refused (`ChainUnanchored`)."""
    row = s.get(ChainHead, key)
    if row is None and count_existing():
        # Anchoring from the current tail here would let someone who deleted the newest events and the head record
        # have the shortened chain blessed by the next legitimate append. Fail closed; anchoring is explicit.
        raise ChainUnanchored(f"{key} has events but no recorded head; run `python -m app.cli anchor-chains` "
                              "if it predates head recording, otherwise investigate")
    length = (row.length if row else 0) + 1
    mac = keyring().mac(_head_data(key, length, head))
    if row is None:
        s.add(ChainHead(chain_key=key, org_id=org_id, length=length, head_hash=head, mac=mac, updated_at=utcnow()))
    else:
        row.length, row.head_hash, row.mac, row.updated_at = length, head, mac, utcnow()
        s.add(row)


def anchor_missing_heads(s: Session) -> int:
    """Record a head for every chain that has events and none: trust on first use, once, explicitly.

    Production does this in migration 0004. Development databases are built without migrations, so `init_db` calls it,
    and `python -m app.cli anchor-chains` runs it on demand. Returns how many chains it anchored."""
    from ..models import AuditEvent, LedgerEvent

    made = 0
    for prefix, model, col in (("ledger", LedgerEvent, LedgerEvent.extensyv_id), ("audit", AuditEvent, AuditEvent.org_id)):
        for ident, org_id, count in s.exec(select(col, func.max(model.org_id), func.count()).group_by(col)).all():
            key = f"{prefix}:{ident}"
            if s.get(ChainHead, key) is not None:
                continue
            head = s.exec(select(model.hash).where(col == ident).order_by(model.seq.desc()).limit(1)).first()
            s.add(ChainHead(chain_key=key, org_id=org_id or "", length=count, head_hash=head,
                            mac=keyring().mac(_head_data(key, count, head)), updated_at=utcnow()))
            made += 1
    s.commit()
    return made


def check_anchor(s: Session, key: str, walk: Callable[[], tuple[int, str]]) -> dict[str, Any]:
    """Compare a walked chain, `walk() -> (length, head_hash)`, with the recorded head.

    Returns `{length, head, anchored, reason}`; `reason` is None when the chain matches its anchor (or has none).
    The head is read before and after the walk. An append that lands in between changes it, and the check is
    repeated, so a concurrent append is not reported as tampering."""
    for _ in range(3):
        before = _read_head(s, key)
        length, head = walk()
        after = _read_head(s, key)
        if (before and before.length, before and before.head_hash) == (after and after.length, after and after.head_hash):
            break
    out: dict[str, Any] = {"length": length, "head": head, "anchored": after is not None, "reason": None}
    if after is None:
        # events without a recorded head: either the head was removed (together with the newest events, perhaps) or
        # the chain predates head recording and was never anchored. Both need a person to look; neither verifies.
        out["reason"] = "unanchored" if length > 0 else None
        return out
    if not keyring().check_mac(_head_data(key, after.length, after.head_hash), after.mac):
        out["reason"] = "anchor_invalid"
    elif length < after.length:
        out["reason"] = "truncated"
    elif length != after.length or head != after.head_hash:
        out["reason"] = "head_mismatch"
    return out


def next_seq(s: Session) -> int:
    return allocate_seq(s.connection())


def ts(value) -> str | None:  # noqa: ANN001
    return iso(value)


local_lock = _local_lock
