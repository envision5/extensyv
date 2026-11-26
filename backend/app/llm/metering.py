"""Per-organization LLM usage metering and monthly call budgets.

The orchestrator sets `current_org` for each deliberation task; every station call made inside that task is counted
against the organization. Over budget, the call fails with BudgetExceeded and the agent abstains visibly.
"""
from __future__ import annotations

import contextvars
from collections.abc import Callable
from typing import TypeVar

from pydantic import BaseModel
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import select

from .. import metrics
from ..db import session_scope
from ..models import LlmUsage, Organization
from ..util import utcnow
from .client import LLMClient, LLMError

T = TypeVar("T", bound=BaseModel)
current_org: contextvars.ContextVar[str | None] = contextvars.ContextVar("llm_org", default=None)
usage_acc: contextvars.ContextVar[dict | None] = contextvars.ContextVar("llm_usage", default=None)


import contextlib
@contextlib.contextmanager
def for_org(org_id: str):  # noqa: ANN201
    """Run a block so its model calls use the organization's own provider and count against its monthly budget. The
    orchestrator does this for deliberations; flows and prep do it for theirs."""
    token = current_org.set(org_id)
    try:
        yield
    finally:
        current_org.reset(token)
class BudgetExceeded(LLMError):
    pass


def month() -> str:
    return utcnow().strftime("%Y-%m")


def calls_this_month(org_id: str) -> int:
    with session_scope() as s:
        row = s.exec(select(LlmUsage).where(LlmUsage.org_id == org_id, LlmUsage.month == month())).first()
        return row.calls if row else 0


def check_budget(org_id: str, station: str) -> None:
    """Raise BudgetExceeded when the organization's monthly call budget is used up."""
    with session_scope() as s:
        org = s.get(Organization, org_id)
        budget = org.settings.get("llm_monthly_call_budget") if org else None
    if budget and calls_this_month(org_id) >= int(budget):
        metrics.llm_calls.labels(station, "harness", "over_budget").inc()
        raise BudgetExceeded("this organization's monthly LLM budget is used up")


def record(org_id: str, station: str, prompt_tokens: int, completion_tokens: int, calls: int = 1) -> None:
    m = month()
    for _ in range(2):
        with session_scope() as s:
            n = s.execute(update(LlmUsage).where(LlmUsage.org_id == org_id, LlmUsage.month == m).values(
                calls=LlmUsage.calls + calls, prompt_tokens=LlmUsage.prompt_tokens + prompt_tokens,
                completion_tokens=LlmUsage.completion_tokens + completion_tokens)).rowcount
            if n:
                row = s.exec(select(LlmUsage).where(LlmUsage.org_id == org_id, LlmUsage.month == m)).first()
                row.by_station = {**row.by_station, station: row.by_station.get(station, 0) + calls}
                s.add(row)
                s.commit()
                return
            try:
                s.add(LlmUsage(org_id=org_id, month=m, calls=calls, prompt_tokens=prompt_tokens,
                               completion_tokens=completion_tokens, by_station={station: calls}))
                s.commit()
                return
            except IntegrityError:  # another process created the row first: retry the update
                s.rollback()


class MeteredClient(LLMClient):
    """Wraps any provider client with budget checks and usage accounting."""

    def __init__(self, inner: LLMClient):
        self.inner = inner
        self.provider = inner.provider

    def describe(self) -> dict:
        return self.inner.describe()

    async def structured(self, *, station: str, system: str, user: str, schema: type[T],
                         offline: Callable[[], T]) -> T:
        org_id = current_org.get()
        if org_id:
            with session_scope() as s:
                org = s.get(Organization, org_id)
                budget = org.settings.get("llm_monthly_call_budget") if org else None
            if budget and calls_this_month(org_id) >= int(budget):
                metrics.llm_calls.labels(station, self.provider, "over_budget").inc()
                raise BudgetExceeded("this organization's monthly LLM budget is used up")
        target = self.inner
        if org_id:
            from ..services import llm_config
            target = llm_config.client_for(org_id, platform=self.inner) or self.inner  # the organization's own provider or models, if set
        acc = {"prompt_tokens": 0, "completion_tokens": 0}
        token = usage_acc.set(acc)
        try:
            out = await target.structured(station=station, system=system, user=user, schema=schema,
                                          offline=offline)
            metrics.llm_calls.labels(station, self.provider, "ok").inc()
            return out
        except Exception:
            metrics.llm_calls.labels(station, self.provider, "error").inc()
            raise
        finally:
            usage_acc.reset(token)
            if org_id:
                record(org_id, station, acc["prompt_tokens"], acc["completion_tokens"])
