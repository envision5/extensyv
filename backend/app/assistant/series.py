"""Recurring Extensyvs. A series creates each occurrence as an ordinary new Extensyv `lead_hours` before it starts, so people have time
to prepare. What it never does: copy a mandate (everyone sets and locks their own again, every time), lock anything, or start
anything. The scheduler calls `tick`; two workers create an occurrence once because `SeriesRun` has a unique key."""
from __future__ import annotations
import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from sqlalchemy import update as sql_update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from .. import tenancy
from ..db import session_scope
from ..models import Decision, Mandate, Extensyv, ExtensyvSeries, SeriesRun
from ..services import audit, guests, extensyvs
from ..services.errors import Invalid, NotFound
from ..util import iso, to_utc, utcnow
from . import recurrence, templates
if TYPE_CHECKING:
    from ..runtime import Runtime
log = logging.getLogger("extensyv.series")
MAX_SERIES_PER_PERSON = 30
MAX_LEAD_HOURS = 24 * 14
RETRY_AFTER = timedelta(minutes=15)
GOVERNANCE = ("rule", "threshold", "approver_ids", "veto_ids", "quorum", "voters", "notice_hours")
def _check_lead(hours: int) -> int:
    if isinstance(hours, bool) or not isinstance(hours, int) or not 1 <= hours <= MAX_LEAD_HOURS:
        raise Invalid(f"lead_hours is a whole number from 1 to {MAX_LEAD_HOURS}")
    return hours
def out(row: ExtensyvSeries) -> dict[str, Any]:
    rule = row.rule or {}
    t = row.template or {}
    return {"id": row.id, "title": row.title, "owner_id": row.owner_id, "rule": rule, "describe": recurrence.describe(rule) if rule else "",
            "next_start": iso(row.next_start), "lead_hours": row.lead_hours, "active": row.active,
            "last_extensyv_id": row.last_extensyv_id, "last_error": row.last_error, "format": t.get("format", "decision"),
            "invitees": len(t.get("invitees", [])), "decisions": len(t.get("decisions", [])), "source": row.source or {}}
def _own(s: Session, org_id: str, actor_id: str, series_id: str) -> ExtensyvSeries:
    row = s.get(ExtensyvSeries, series_id)
    if row is None or row.org_id != org_id or row.owner_id != actor_id:
        raise NotFound("Series not found")
    return row
def listing(s: Session, org_id: str, user_id: str) -> list[dict[str, Any]]:
    rows = s.exec(select(ExtensyvSeries).where(ExtensyvSeries.org_id == org_id, ExtensyvSeries.owner_id == user_id)
                  .order_by(ExtensyvSeries.next_start)).all()
    return [out(r) for r in rows]
def create(s: Session, org_id: str, owner_id: str, *, draft: dict[str, Any], rule: dict[str, Any], lead_hours: int = 24,
           source: dict[str, Any] | None = None, after: datetime | None = None) -> dict[str, Any]:
    """A series from a draft. The first occurrence is the first time the rule gives after `after` (default: now)."""
    rule = recurrence.validate(rule)
    lead_hours = _check_lead(lead_hours)
    mine = s.exec(select(ExtensyvSeries).where(ExtensyvSeries.org_id == org_id, ExtensyvSeries.owner_id == owner_id)).all()
    if len(mine) >= MAX_SERIES_PER_PERSON:
        raise Invalid(f"You can keep up to {MAX_SERIES_PER_PERSON} recurring Extensyvs")
    template = templates.normalize(s, org_id, owner_id, draft)
    row = ExtensyvSeries(org_id=org_id, owner_id=owner_id, title=template["title"], template=template, rule=rule, lead_hours=lead_hours,
                       next_start=recurrence.first_after(rule, to_utc(after or utcnow())), source=source or {})
    s.add(row)
    s.commit()
    audit.record(org_id, "series_created", owner_id, target_id=row.id, payload={"rule": rule, "lead_hours": lead_hours})
    return out(row)
def draft_of_extensyv(s: Session, extensyv: Extensyv) -> dict[str, Any]:
    """What an occurrence is made from, read off an existing Extensyv. Mandates are not part of it."""
    people = s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv.id)).all()
    decisions = []
    for d in s.exec(select(Decision).where(Decision.extensyv_id == extensyv.id).order_by(Decision.created_at)).all():
        spec: dict[str, Any] = {"title": d.title, "description": d.description, "decision_type": d.decision_type,
                                "options": [dict(o) for o in d.options]}
        if d.decider_id != extensyv.owner_id:
            spec["decider_id"] = d.decider_id
        if d.rule != "single":
            spec.update({k: getattr(d, k) for k in GOVERNANCE if getattr(d, k) not in (None, [], 0)})
        decisions.append(spec)
    return {"title": extensyv.title, "objective": extensyv.objective, "agenda": list(extensyv.agenda or []), "format": extensyv.format,
            "format_config": dict(extensyv.format_config or {}), "duration_minutes": extensyv.duration_minutes, "decisions": decisions,
            "invitees": [{"user_id": m.user_id, "authority_level": m.authority_level} for m in people if m.user_id != extensyv.owner_id],
            "constraints": [dict(c) for c in extensyv.constraints or []], "effort": None if extensyv.effort_auto else extensyv.effort}
def create_from_extensyv(s: Session, org_id: str, owner_id: str, extensyv_id: str, *, rule: dict[str, Any], lead_hours: int = 24) -> dict[str, Any]:
    m = s.get(Extensyv, extensyv_id)
    if m is None or m.org_id != org_id:
        raise NotFound("Extensyv not found")
    if m.owner_id != owner_id:
        raise NotFound("Extensyv not found")  # only the owner can make an Extensyv recur
    if m.shadow:
        raise Invalid("A shadow Extensyv is compared with one real meeting and does not repeat")
    after = max(to_utc(m.start_time), to_utc(utcnow()))
    return create(s, org_id, owner_id, draft=draft_of_extensyv(s, m), rule=rule, lead_hours=lead_hours,
                  source={"extensyv_id": m.id}, after=after)
def update(s: Session, org_id: str, actor_id: str, series_id: str, *, rule: dict[str, Any] | None = None, lead_hours: int | None = None,
           draft: dict[str, Any] | None = None) -> dict[str, Any]:
    row = _own(s, org_id, actor_id, series_id)
    if rule is not None:
        row.rule = recurrence.validate(rule)
        row.next_start = recurrence.first_after(row.rule, to_utc(utcnow()))
    if lead_hours is not None:
        row.lead_hours = _check_lead(lead_hours)
    if draft is not None:
        row.template = templates.normalize(s, org_id, actor_id, draft)
        row.title = row.template["title"]
    row.last_error = None
    row.updated_at = utcnow()
    s.add(row)
    s.commit()
    audit.record(org_id, "series_updated", actor_id, target_id=row.id, payload={"rule": row.rule, "lead_hours": row.lead_hours})
    return out(row)
def set_active(s: Session, org_id: str, actor_id: str, series_id: str, active: bool) -> dict[str, Any]:
    row = _own(s, org_id, actor_id, series_id)
    row.active = active
    if active:  # coming back never creates the occurrences that passed while it was paused
        row.next_start = recurrence.first_after(row.rule, to_utc(utcnow()))
        row.last_error = None
    row.updated_at = utcnow()
    s.add(row)
    s.commit()
    audit.record(org_id, "series_resumed" if active else "series_paused", actor_id, target_id=row.id)
    return out(row)
def skip_next(s: Session, org_id: str, actor_id: str, series_id: str) -> dict[str, Any]:
    row = _own(s, org_id, actor_id, series_id)
    skipped = row.next_start
    row.next_start = recurrence.next_after(row.rule, to_utc(row.next_start))
    row.updated_at = utcnow()
    s.add(row)
    s.commit()
    audit.record(org_id, "series_occurrence_skipped", actor_id, target_id=row.id, payload={"starts_at": iso(skipped), "count": 1})
    return out(row)
def remove(s: Session, org_id: str, actor_id: str, series_id: str) -> None:
    """Stops the series. Extensyvs it already created stay exactly as they are."""
    row = _own(s, org_id, actor_id, series_id)
    for run in s.exec(select(SeriesRun).where(SeriesRun.series_id == row.id)).all():
        s.delete(run)
    s.delete(row)
    s.commit()
    audit.record(org_id, "series_removed", actor_id, target_id=series_id)
# ----------------------------------------------------------------------------------------------- the scheduler
def _advance(series_id: str, expected: datetime, to: datetime) -> bool:
    """Move `next_start` only if it is still `expected`, so a second worker does not move it twice."""
    with session_scope() as s:
        res = s.exec(sql_update(ExtensyvSeries).where(ExtensyvSeries.id == series_id, ExtensyvSeries.next_start == expected)
                     .values(next_start=to, updated_at=utcnow()))
        s.commit()
        return bool(res.rowcount)
def _fail(series_id: str, message: str) -> None:
    with session_scope() as s:
        row = s.get(ExtensyvSeries, series_id)
        if row is not None:
            row.last_error = message[:300]
            row.updated_at = utcnow()
            s.add(row)
            s.commit()
def _usable(s: Session, org_id: str, invitees: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], int]:
    """People who can still be invited. Someone who left or became a guest is dropped and counted, not allowed to stop the series."""
    keep, dropped = [], 0
    for inv in invitees:
        try:
            extensyvs._require_user(s, inv["user_id"], org_id)
            guests.check_invitable(s, org_id, None, inv["user_id"], inv.get("authority_level", "consulted"))
            keep.append(inv)
        except Exception:  # noqa: BLE001 - any refusal means this person cannot be invited now
            dropped += 1
    return keep, dropped
def _title(template: dict[str, Any], starts: datetime, tz: str) -> str:
    local = to_utc(starts).astimezone(recurrence.zone(tz))
    return f"{template['title']} ({local.strftime('%Y-%m-%d')})"[:200]
async def _run_one(series_id: str, org_id: str, now: datetime) -> str:
    """'created', 'skipped' or '' for nothing to do."""
    with tenancy.as_tenant(org_id), session_scope() as s:
        row = s.get(ExtensyvSeries, series_id)
        if row is None or not row.active:
            return ""
        if row.last_error and row.updated_at and to_utc(row.updated_at) > now - RETRY_AFTER:
            return ""
        raw_start = row.next_start
        starts = to_utc(raw_start)
        if starts - timedelta(hours=row.lead_hours) > now:
            return ""
        rule, template, owner_id = dict(row.rule), dict(row.template), row.owner_id
        if starts <= now:  # the scheduler was down past the start: that occurrence is not created late
            nxt, n = starts, 0
            while nxt <= now and n < 400:
                nxt, n = recurrence.next_after(rule, nxt), n + 1
            if _advance(series_id, raw_start, nxt):
                audit.record(org_id, "series_occurrence_skipped", "system", target_id=series_id,
                             payload={"starts_at": iso(starts), "count": n, "reason": "missed"})
            return "skipped"
        run = SeriesRun(org_id=org_id, series_id=series_id, starts_at=starts)
        s.add(run)
        try:
            s.flush()
        except IntegrityError:  # another worker has this occurrence
            s.rollback()
            _advance(series_id, raw_start, recurrence.next_after(rule, starts))
            return ""
        invitees, dropped = _usable(s, org_id, template.get("invitees", []))
        extensyv = extensyvs.create_extensyv(
            s, org_id, owner_id, title=_title(template, starts, rule["tz"]), objective=template.get("objective", ""),
            agenda=template.get("agenda", []), constraint_list=template.get("constraints", []), start_time=starts,
            duration_minutes=template.get("duration_minutes", 30), invitees=invitees,
            decision_specs=[dict(d) for d in template.get("decisions", [])], fmt=template.get("format", "decision"),
            effort=template.get("effort"), format_config=template.get("format_config", {}))
        extensyv_id = extensyv.id
        run = s.exec(select(SeriesRun).where(SeriesRun.series_id == series_id, SeriesRun.starts_at == starts)).one()
        run.extensyv_id = extensyv_id
        s.add(run)
        s.commit()
    _advance(series_id, raw_start, recurrence.next_after(rule, starts))
    with session_scope() as s:
        row = s.get(ExtensyvSeries, series_id)
        if row is not None:
            row.last_extensyv_id, row.last_error = extensyv_id, None
            s.add(row)
            s.commit()
    audit.record(org_id, "series_occurrence_created", "system", target_id=series_id,
                 payload={"extensyv_id": extensyv_id, "starts_at": iso(starts), "dropped_invitees": dropped})
    return "created"
async def tick(rt: "Runtime", now: datetime | None = None) -> dict[str, int]:
    """One scheduler pass. A series that fails is marked and retried later; it never stops the others."""
    now = to_utc(now or utcnow())
    stats = {"created": 0, "skipped": 0, "failed": 0}
    with session_scope() as s:
        rows = s.exec(select(ExtensyvSeries.id, ExtensyvSeries.org_id, ExtensyvSeries.next_start, ExtensyvSeries.lead_hours)
                      .where(ExtensyvSeries.active == True)).all()  # noqa: E712
    due = [(sid, org) for sid, org, nxt, lead in rows if to_utc(nxt) - timedelta(hours=lead) <= now][:100]
    for sid, org in due:
        try:
            result = await _run_one(sid, org, now)
            if result:
                stats[result] += 1
        except Exception as e:  # noqa: BLE001
            log.exception("series %s failed", sid)
            _fail(sid, f"{type(e).__name__}: {str(e)[:200]}")
            stats["failed"] += 1
    return stats
