"""Live meetings: when deliberation needs people in a room (`live_meeting_requested`), find the first slot within
three working days that is free for every attendee, create the calendar event with the agenda and a link to the
Extensyv, write `live_meeting_booked` to the ledger and tell the attendees."""
from __future__ import annotations

from typing import Any

from sqlmodel import select

from ..config import get_settings
from ..db import session_scope
from ..events import hub
from ..models import Decision, IntegrationJob, Extensyv, User
from ..services import ledger, notify
from ..util import iso
from . import calendar, jobs
from .http import NotConnected


def on_live_meeting_requested(extensyv_id: str, decision_id: str | None = None, reason: str = "",
                              suggested_minutes: int | None = None, attendee_ids: list[str] | None = None,
                              agenda: list[str] | str | None = None, **_: Any) -> None:
    with session_scope() as s:
        m = s.get(Extensyv, extensyv_id)
        if m is None:
            return
        if isinstance(agenda, str):
            agenda = [x.strip() for x in agenda.splitlines() if x.strip()]
        jobs.enqueue(m.org_id, "book_meeting", target_id=extensyv_id, s=s, payload={
            "extensyv_id": extensyv_id, "decision_id": decision_id, "reason": (reason or "")[:1000],
            "minutes": max(15, min(int(suggested_minutes or 30), 180)),
            "attendee_ids": list(dict.fromkeys(attendee_ids or [])), "agenda": [str(a)[:300] for a in agenda or []]})


def _description(title: str, reason: str, agenda: list[str]) -> str:
    lines = [f"Extensyv asked for a short live discussion: {title}."]
    if reason:
        lines.append(f"Why: {reason}")
    if agenda:
        lines.append("Agenda:")
        lines += [f"- {a}" for a in agenda]
    return "\n".join(lines)


async def run_book_meeting(job: IntegrationJob) -> dict[str, Any]:
    p = job.payload
    if job.result.get("event_id"):  # created on an earlier attempt; only the bookkeeping failed
        return job.result
    with session_scope() as s:
        m = s.get(Extensyv, p["extensyv_id"])
        if m is None:
            raise jobs.Skip("Extensyv no longer exists")
        d = s.get(Decision, p["decision_id"]) if p.get("decision_id") else None
        ids = p["attendee_ids"] or [m.owner_id]
        users = s.exec(select(User).where(User.id.in_(ids), User.status == "active")).all()
        emails = sorted({u.email for u in users if u.email})
        try:
            conn, row = calendar.resolve_calendar(s, m.org_id, m.owner_id)
        except NotConnected as e:
            raise jobs.Skip(str(e)) from e
        conn_id, provider, tz = conn.id, conn.provider, row.timezone
        title = f"Live discussion: {d.title if d else m.title}"[:200]
        extensyv_title, owner_id = m.title, m.owner_id
    slots = await calendar.availability(conn_id, provider, emails, p["minutes"], tz, count=1)
    link = f"{get_settings().public_url.rstrip('/')}/extensyvs/{p['extensyv_id']}"
    if not slots:
        ledger.record(p["extensyv_id"], "live_meeting_unbooked", "system",
                      {"reason": "no common free slot within 3 working days", "attendee_ids": ids},
                      p.get("decision_id"))
        with session_scope() as s:
            owner = s.get(User, owner_id)
        if owner:
            notify.enqueue(owner.email, f"No free slot for: {title}",
                           f"Extensyv could not find {p['minutes']} minutes that suit everyone within three working "
                           f"days for \"{extensyv_title}\". Please arrange the discussion yourself:\n{link}\n", job.org_id)
        raise jobs.Skip("no common free slot within 3 working days")
    start, end = slots[0]
    created = await (await calendar.calendar_for(conn_id, provider)).create_event(
        title=title, text=_description(title, p.get("reason", ""), p.get("agenda", [])), start=start, end=end,
        attendees=emails, link=link)
    result = {"provider": provider, "event_id": created["event_id"], "url": created.get("url"),
              "start": iso(start), "end": iso(end)}
    with session_scope() as s:  # remember the event first so a retry never books twice
        row = s.get(IntegrationJob, job.id)
        row.result = result
        s.add(row)
        s.commit()
    ledger.record(p["extensyv_id"], "live_meeting_booked", "system",
                  {**result, "minutes": p["minutes"], "attendee_ids": ids, "reason": p.get("reason", "")},
                  p.get("decision_id"))
    hub.publish({"type": "live_meeting_booked", "decision_id": p.get("decision_id"), "start": iso(start)},
                p["extensyv_id"])
    for u in users:
        notify.enqueue(u.email, f"Booked: {title}",
                       f"A {p['minutes']}-minute live discussion for \"{extensyv_title}\" is booked for "
                       f"{iso(start)} (UTC). The calendar invitation follows.\n{link}\n", job.org_id)
    return result
