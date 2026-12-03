"""Job queue and leases in the database, so any number of API and worker replicas can run safely.

- A decision iteration is a `Job`. Workers claim queued jobs atomically (`FOR UPDATE SKIP LOCKED` on PostgreSQL)
  and renew a lease while they run them. A job whose lease expires belonged to a worker that died.
- Singleton duties (the scheduler) take a named `Lease`.
"""
from __future__ import annotations

import os
import socket
import uuid
from datetime import timedelta

from sqlalchemy import or_, text, update
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from ..db import session_scope
from ..models import Job, Lease
from ..util import utcnow

ACTIVE = ("queued", "running")


def worker_id() -> str:
    return f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:6]}"


def enqueue_iteration(decision_id: str) -> bool:
    """Queue one iteration unless one is already queued or running for this decision."""
    with session_scope() as s:
        if s.exec(select(Job.id).where(Job.decision_id == decision_id, Job.status.in_(ACTIVE))).first():
            return False
        s.add(Job(kind="iteration", decision_id=decision_id))
        s.commit()
        return True


def enqueue_format(extensyv_id: str) -> bool:
    """Queue a run of a non-decision format (services/formats). `kind="format"` jobs carry the Extensyv id in the
    `decision_id` column (the job's subject), so leases, reaping and claiming work unchanged."""
    with session_scope() as s:
        if s.exec(select(Job.id).where(Job.decision_id == extensyv_id, Job.status.in_(ACTIVE))).first():
            return False
        s.add(Job(kind="format", decision_id=extensyv_id))
        s.commit()
        return True


def has_active_job(decision_id: str) -> bool:
    with session_scope() as s:
        return s.exec(select(Job.id).where(Job.decision_id == decision_id, Job.status.in_(ACTIVE))).first() is not None


def claim(owner: str, lease_seconds: float, limit: int = 1) -> list[Job]:
    """Take up to `limit` queued jobs for `owner`."""
    now = utcnow()
    expires = now + timedelta(seconds=lease_seconds)
    claimed: list[Job] = []
    with session_scope() as s:
        conn = s.connection()
        if conn.dialect.name == "postgresql":
            rows = conn.execute(text(
                "UPDATE jobs SET status='running', lease_owner=:o, lease_expires_at=:e, attempts=attempts+1 "
                "WHERE id IN (SELECT id FROM jobs WHERE status='queued' ORDER BY created_at "
                "FOR UPDATE SKIP LOCKED LIMIT :n) RETURNING id"), {"o": owner, "e": expires.replace(tzinfo=None),
                                                                 "n": limit}).all()
            s.commit()
            ids = [r[0] for r in rows]
        else:
            ids = []
            for jid in s.exec(select(Job.id).where(Job.status == "queued").order_by(Job.created_at).limit(limit)).all():
                n = s.execute(update(Job).where(Job.id == jid, Job.status == "queued").values(
                    status="running", lease_owner=owner, lease_expires_at=expires, attempts=Job.attempts + 1)).rowcount
                if n:
                    ids.append(jid)
            s.commit()
        for jid in ids:
            claimed.append(s.get(Job, jid))
    return claimed


def renew(owner: str, job_ids: list[str], lease_seconds: float) -> None:
    if not job_ids:
        return
    with session_scope() as s:
        s.execute(update(Job).where(Job.id.in_(job_ids), Job.lease_owner == owner, Job.status == "running")
                  .values(lease_expires_at=utcnow() + timedelta(seconds=lease_seconds)))
        s.commit()


def finish(job_id: str, ok: bool, error: str | None = None) -> None:
    with session_scope() as s:
        j = s.get(Job, job_id)
        if j:
            j.status, j.last_error, j.finished_at = ("done" if ok else "failed"), error, utcnow()
            s.add(j)
            s.commit()


def release_owned(owner: str) -> list[str]:
    """Graceful shutdown: fail this worker's running jobs; returns their decision ids."""
    with session_scope() as s:
        rows = s.exec(select(Job).where(Job.lease_owner == owner, Job.status == "running")).all()
        out = []
        for j in rows:
            j.status, j.last_error, j.finished_at = "failed", "worker stopped", utcnow()
            s.add(j)
            out.append(j.decision_id)
        s.commit()
    return [d for d in out if d]


def reap_expired(all_running: bool = False) -> list[str]:
    """Fail jobs whose worker stopped renewing their lease. Returns the affected decision ids."""
    now = utcnow()
    with session_scope() as s:
        q = select(Job).where(Job.status == "running")
        if not all_running:
            q = q.where(or_(Job.lease_expires_at.is_(None), Job.lease_expires_at < now))
        rows = s.exec(q).all()
        out = []
        for j in rows:
            j.status, j.last_error, j.finished_at = "failed", "lease expired (worker died)", now
            s.add(j)
            out.append(j.decision_id)
        s.commit()
    return [d for d in out if d]


def purge_finished(older_than: timedelta = timedelta(days=7)) -> None:
    with session_scope() as s:
        for j in s.exec(select(Job).where(Job.status.in_(["done", "failed"]),
                                          Job.finished_at < utcnow() - older_than)).all():
            s.delete(j)
        s.commit()


def acquire_lease(name: str, owner: str, seconds: float) -> bool:
    """Take or renew a named lease. True while `owner` holds it."""
    now = utcnow()
    expires = now + timedelta(seconds=seconds)
    with session_scope() as s:
        n = s.execute(update(Lease).where(Lease.name == name, or_(Lease.owner == owner, Lease.expires_at < now))
                      .values(owner=owner, expires_at=expires)).rowcount
        s.commit()
        if n:
            return True
        if s.get(Lease, name) is None:
            try:
                s.add(Lease(name=name, owner=owner, expires_at=expires))
                s.commit()
                return True
            except IntegrityError:
                s.rollback()
        return False


def release_lease(name: str, owner: str) -> None:
    with session_scope() as s:
        s.execute(update(Lease).where(Lease.name == name, Lease.owner == owner).values(expires_at=utcnow()))
        s.commit()
