"""The integration outbox. Hook handlers only insert `integration_jobs` rows; `deliver_pending()` (called by the
scheduler) claims them with a conditional update, so several workers never run the same job, and retries failures
with backoff. External APIs therefore never slow down or break deliberation.
"""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from sqlalchemy import or_, update
from sqlmodel import Session, select

from .. import tenancy
from ..db import session_scope
from ..models import IntegrationJob
from ..util import iso, utcnow
from .http import NotConnected, ProviderError

log = logging.getLogger("extensyv.integrations")
MAX_ATTEMPTS = 6
BACKOFF_SECONDS = (30, 120, 600, 1800, 3600)
STALE_RUNNING = timedelta(minutes=10)
Handler = Callable[[IntegrationJob], Awaitable[dict[str, Any] | None]]


class Skip(Exception):
    """Nothing to do (e.g. no connection or no linked chat user): the job ends as `skipped`, not failed."""


def _handlers() -> dict[str, Handler]:
    from . import booking, chat, sync
    return {"task_sync": sync.run_task_sync, "asana_webhook": sync.run_asana_webhook,
            "book_meeting": booking.run_book_meeting, "chat_card": chat.run_chat_card,
            "chat_checkin": chat.run_chat_checkin, "chat_ping": chat.run_chat_ping}


def enqueue(org_id: str, kind: str, *, provider: str | None = None, target_id: str | None = None,
            payload: dict[str, Any] | None = None, coalesce: bool = False, once: bool = False,
            s: Session | None = None) -> str | None:
    """Queue one job. With `coalesce`, a queued job of the same kind, provider and target absorbs this one; with
    `once`, any earlier job for them that did not fail does (one chat message per card and provider)."""
    def run(s: Session) -> str | None:
        if (coalesce or once) and target_id:
            q = select(IntegrationJob).where(IntegrationJob.kind == kind, IntegrationJob.target_id == target_id,
                                             IntegrationJob.provider == provider)
            q = q.where(IntegrationJob.status == "queued") if not once else q.where(IntegrationJob.status != "failed")
            existing = s.exec(q).first()
            if existing:
                return existing.id
        job = IntegrationJob(org_id=org_id, kind=kind, provider=provider, target_id=target_id, payload=payload or {})
        s.add(job)
        s.commit()
        return job.id
    if s is not None:
        return run(s)
    with tenancy.as_tenant(org_id), session_scope() as s2:
        return run(s2)


def job_out(j: IntegrationJob) -> dict[str, Any]:
    return {"id": j.id, "kind": j.kind, "provider": j.provider, "target_id": j.target_id, "status": j.status,
            "attempts": j.attempts, "last_error": j.last_error, "result": j.result, "created_at": iso(j.created_at),
            "updated_at": iso(j.updated_at), "run_after": iso(j.run_after)}


def recent(s: Session, org_id: str, status: str | None = None, limit: int = 100) -> list[IntegrationJob]:
    q = select(IntegrationJob).where(IntegrationJob.org_id == org_id)
    if status:
        q = q.where(IntegrationJob.status == status)
    return list(s.exec(q.order_by(IntegrationJob.created_at.desc()).limit(min(max(limit, 1), 500))).all())


async def run_one(job_id: str) -> str:
    """Claim and run one job; returns its final status ("" when another worker had it)."""
    now = utcnow()
    with session_scope() as s:
        claimed = s.execute(update(IntegrationJob).where(
            IntegrationJob.id == job_id,
            or_(IntegrationJob.status == "queued",
                (IntegrationJob.status == "running") & (IntegrationJob.updated_at < now - STALE_RUNNING)))
            .values(status="running", attempts=IntegrationJob.attempts + 1, updated_at=now)).rowcount
        s.commit()
        job = s.get(IntegrationJob, job_id) if claimed else None
    if job is None:
        return ""
    handler = _handlers().get(job.kind)
    result: dict[str, Any] | None = None
    status, err, retry = "done", None, False
    try:
        if handler is None:
            raise Skip(f"unknown job kind {job.kind}")
        with tenancy.as_tenant(job.org_id):
            result = await handler(job)
    except Skip as e:
        status, err = "skipped", str(e)[:500]
    except NotConnected as e:
        status, err = "failed", f"not connected: {e}"[:500]
    except ProviderError as e:
        status, err, retry = "failed", str(e)[:500], e.retryable
    except Exception as e:  # noqa: BLE001 - a bug in one job must not stop the outbox
        log.exception("integration job %s (%s) crashed", job.id, job.kind)
        status, err, retry = "failed", f"{type(e).__name__}: {str(e)[:300]}", True
    with session_scope() as s:
        row = s.get(IntegrationJob, job_id)
        if retry and row.attempts < MAX_ATTEMPTS:
            status = "queued"
            row.run_after = utcnow() + timedelta(seconds=BACKOFF_SECONDS[min(row.attempts, len(BACKOFF_SECONDS)) - 1])
        row.status, row.last_error, row.updated_at = status, err, utcnow()
        if result is not None:
            row.result = result
        s.add(row)
        s.commit()
    if err:
        log.warning("integration job %s %s/%s: %s", job.id, job.kind, job.provider, err)
    return status


async def deliver_pending(limit: int = 25) -> int:
    """Run due jobs. Call this from the scheduler loop, next to webhooks.deliver_pending(). Returns jobs done."""
    now = utcnow()
    with session_scope() as s:
        ids = list(s.exec(select(IntegrationJob.id).where(IntegrationJob.status == "queued",
                                                          IntegrationJob.run_after <= now)
                          .order_by(IntegrationJob.created_at).limit(limit)).all())
        stale = list(s.exec(select(IntegrationJob.id).where(IntegrationJob.status == "running",
                                                            IntegrationJob.updated_at < now - STALE_RUNNING)
                            .limit(limit)).all())
    done = 0
    for jid in ids + stale:
        if await run_one(jid) == "done":
            done += 1
    return done
