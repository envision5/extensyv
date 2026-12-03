"""Multi-process safety on PostgreSQL. Skipped unless EXTENSYV_TEST_DB_URL points at a PostgreSQL database.

These tests bypass the in-process lock so that only the database (advisory locks, SKIP LOCKED) keeps the hash
chains and the job queue correct, which is the situation with several replicas.
"""
from __future__ import annotations

import contextlib
import threading

import pytest

from app import db
from app.db import session_scope
from app.models import Extensyv
from app.orchestrator import jobs
from app.services import chain, ledger
from tests.conftest import PG_URL, reset_postgres

pytestmark = pytest.mark.skipif(not PG_URL, reason="set EXTENSYV_TEST_DB_URL to a PostgreSQL URL")


@pytest.fixture
def pg(people):
    with session_scope() as s:
        from datetime import datetime, timedelta, timezone
        s.add(Extensyv(id="m-pg", org_id="acme-org", owner_id="alice", title="pg",
                     start_time=datetime.now(timezone.utc) + timedelta(days=30)))
        s.commit()
    return "m-pg"


def test_concurrent_ledger_appends_never_fork_the_chain(pg, monkeypatch):
    monkeypatch.setattr(chain, "local_lock", contextlib.nullcontext())  # as if each thread were its own process

    def append(n: int) -> None:
        for i in range(15):
            ledger.record(pg, "test_event", f"writer-{n}", {"i": i})

    threads = [threading.Thread(target=append, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    with session_scope() as s:
        result = ledger.verify(s, pg)
    assert result["ok"] and result["events"] == 8 * 15


def test_two_workers_never_claim_the_same_job(pg):
    for i in range(40):
        jobs.enqueue_iteration(f"d-{i}")
    claimed: dict[str, list[str]] = {"a": [], "b": [], "c": []}

    def worker(name: str) -> None:
        while True:
            got = jobs.claim(name, lease_seconds=30, limit=3)
            if not got:
                return
            claimed[name] += [j.decision_id for j in got]

    threads = [threading.Thread(target=worker, args=(n,)) for n in claimed]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    every = [d for ids in claimed.values() for d in ids]
    assert len(every) == len(set(every)), "a job was claimed twice"
    # the app's own worker is a fourth claimer: together every job was taken exactly once, by its recorded owner
    from sqlmodel import select

    from app.models import Job
    with session_scope() as s:
        rows = {j.decision_id: j for j in s.exec(select(Job)).all()}
    assert len(rows) == 40 and all(j.status != "queued" and j.lease_owner for j in rows.values())
    for name, ids in claimed.items():
        assert all(rows[d].lease_owner == name for d in ids)


def test_schema_comes_from_the_migrations(client):
    with db.get_engine().connect() as conn:
        from sqlalchemy import text
        assert conn.execute(text("SELECT nextval('extensyv_global_seq')")).scalar_one() >= 1
