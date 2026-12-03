"""Shared by the follow-up tests (polls, courses, signatures, the flow steps and the learning format)."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import pytest
from sqlmodel import select
from app.db import session_scope
from app.models import LedgerEvent, Extensyv
from tests.conftest import h
def in_hours(n: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=n)).isoformat()
def set_status(extensyv_id: str, status: str) -> None:
    with session_scope() as s:
        m = s.get(Extensyv, extensyv_id)
        m.status = status
        s.add(m)
        s.commit()
@pytest.fixture
def room(client, demo, people):
    """Alice's Extensyv, with Bob and Carol taking part, started (nothing is deliberating: the status is set directly)."""
    set_status(demo["id"], "running")
    return demo["id"]
def ledger_events(extensyv_id: str, *types: str) -> list[LedgerEvent]:
    with session_scope() as s:
        rows = s.exec(select(LedgerEvent).where(LedgerEvent.extensyv_id == extensyv_id).order_by(LedgerEvent.seq)).all()
    return [e for e in rows if not types or e.event_type in types]
def post(client, user: str, path: str, body: dict | None = None, expect: int | None = None):
    r = client.post(path, json=body if body is not None else {}, headers=h(user))
    if expect is not None:
        assert r.status_code == expect, f"{path} -> {r.status_code}: {r.text}"
    return r
def get(client, user: str, path: str, expect: int | None = 200):
    r = client.get(path, headers=h(user))
    if expect is not None:
        assert r.status_code == expect, f"{path} -> {r.status_code}: {r.text}"
    return r


def tamper(sql: str, params: dict | None = None) -> None:
    """Change a row the way someone with direct database access would.

    The application role may not change the rows that carry the evidence: no UPDATE on a signature or
    on the ledger, no DELETE on the audit log. So a change the application itself could make would
    prove nothing about `verify`. The threat is the database, not the application, and the test acts
    as the database owner. On SQLite there is only one role and it owns the file.
    """
    from sqlalchemy import create_engine, text

    from app import db
    from tests.conftest import PG_URL

    if not PG_URL:
        with session_scope() as s:
            s.execute(text(sql), params or {})
            s.commit()
        return
    engine = create_engine(db.normalise_url(PG_URL))
    try:
        with engine.begin() as conn:
            conn.execute(text(sql), params or {})
    finally:
        engine.dispose()
