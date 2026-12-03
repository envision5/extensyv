"""Calendars: Google Calendar v3 and Microsoft Graph (Outlook).

- `upcoming()` lists a person's next 14 days with a "could be an Extensyv" score and the reasons for it.
- `convert()` turns one invite into a draft Extensyv for the Setup screen (nothing is created server-side).
- `find_slots()` / `book_live_meeting()` find a free slot across attendees (freeBusy / getSchedule) within three
  working days and create the event with the agenda and a link back to the Extensyv.
"""
from __future__ import annotations

import html
import re
import uuid
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo

from sqlmodel import Session, select

from ..config import get_settings
from ..models import ORG_OWNER, Membership, User
from ..util import iso, to_utc, utcnow
from . import connections
from .http import NotConnected, ProviderError, call

HORIZON_DAYS = 14
WORK_START, WORK_END = time(9, 0), time(17, 0)
KEYWORDS = ("sync", "review", "decision", "decide", "standup", "stand-up", "stand up", "planning", "plan",
            "status", "update", "check-in", "checkin", "retro", "prioriti", "roadmap", "approval", "go/no-go")
NEGATIVE = ("interview", "lunch", "coffee", "1:1", "1-1", "one on one", "offsite", "workshop", "training",
            "social", "party", "focus", "out of office", "ooo", "dentist", "doctor")
THRESHOLD = 60


# ----------------------------------------------------------------------------------------------- parsing
def _parse_dt(value: str | None, tz: str | None = None) -> datetime | None:
    if not value:
        return None
    v = re.sub(r"(\.\d{6})\d+", r"\1", value.replace("Z", "+00:00"))  # Graph sends 7 fractional digits
    dt = datetime.fromisoformat(v)
    if dt.tzinfo is None:
        try:
            dt = dt.replace(tzinfo=ZoneInfo(tz or "UTC"))
        except Exception:  # noqa: BLE001 - Windows zone names ("W. Europe Standard Time"); we ask Graph for UTC
            dt = dt.replace(tzinfo=timezone.utc)
    return to_utc(dt)


def html_to_text(value: str) -> str:
    value = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</li>", "\n", value or "")
    value = re.sub(r"(?i)<li[^>]*>", "- ", value)
    value = re.sub(r"<[^>]+>", "", value)
    return re.sub(r"\n{3,}", "\n\n", html.unescape(value)).strip()


def _google_event(e: dict[str, Any]) -> dict[str, Any] | None:
    start, end = e.get("start") or {}, e.get("end") or {}
    if e.get("status") == "cancelled" or "dateTime" not in start:
        return None  # all-day events are not meetings
    s, t = _parse_dt(start["dateTime"], start.get("timeZone")), _parse_dt(end.get("dateTime"), end.get("timeZone"))
    attendees = [a for a in e.get("attendees", []) if not a.get("resource")]
    return {"provider": "google", "event_id": e["id"], "title": e.get("summary") or "(no title)",
            "description": html_to_text(e.get("description") or ""), "start": s, "end": t,
            "attendees": sorted({(a.get("email") or "").lower() for a in attendees if a.get("email")}),
            "organizer": ((e.get("organizer") or {}).get("email") or "").lower(),
            "recurring": bool(e.get("recurringEventId") or e.get("recurrence")), "web_link": e.get("htmlLink")}


def _graph_event(e: dict[str, Any]) -> dict[str, Any] | None:
    if e.get("isCancelled") or e.get("isAllDay"):
        return None
    start, end = e.get("start") or {}, e.get("end") or {}
    body = e.get("body") or {}
    text = html_to_text(body.get("content", "")) if body.get("contentType") == "html" else body.get("content", "")
    attendees = [a for a in e.get("attendees", []) if a.get("type") != "resource"]
    return {"provider": "microsoft", "event_id": e["id"], "title": e.get("subject") or "(no title)",
            "description": (text or e.get("bodyPreview") or "").strip(),
            "start": _parse_dt(start.get("dateTime"), start.get("timeZone")),
            "end": _parse_dt(end.get("dateTime"), end.get("timeZone")),
            "attendees": sorted({((a.get("emailAddress") or {}).get("address") or "").lower() for a in attendees
                                 if (a.get("emailAddress") or {}).get("address")}),
            "organizer": (((e.get("organizer") or {}).get("emailAddress") or {}).get("address") or "").lower(),
            "recurring": e.get("type") in ("occurrence", "exception", "seriesMaster") or bool(e.get("seriesMasterId")),
            "web_link": e.get("webLink")}


# ----------------------------------------------------------------------------------------------- API clients
@dataclass
class Calendar:
    provider: str
    token: str

    async def list_events(self, start: datetime, end: datetime) -> list[dict[str, Any]]:
        st = get_settings()
        out: list[dict[str, Any]] = []
        if self.provider == "google":
            url = f"{st.google_api_url}/calendar/v3/calendars/primary/events"
            params: dict[str, Any] = {"timeMin": iso(start), "timeMax": iso(end), "singleEvents": "true",
                                      "orderBy": "startTime", "maxResults": 250}
            for _ in range(5):
                body = await call("google", "GET", url, token=self.token, params=params)
                out += [x for x in map(_google_event, body.get("items", [])) if x]
                if not body.get("nextPageToken"):
                    break
                params["pageToken"] = body["nextPageToken"]
        else:
            url: str | None = f"{st.microsoft_graph_url}/me/calendarView"
            params = {"startDateTime": iso(start), "endDateTime": iso(end), "$top": 100,
                      "$orderby": "start/dateTime"}
            for _ in range(5):
                body = await call("microsoft", "GET", url, token=self.token, params=params,
                                  headers={"Prefer": 'outlook.timezone="UTC", outlook.body-content-type="text"'})
                out += [x for x in map(_graph_event, body.get("value", [])) if x]
                url, params = body.get("@odata.nextLink"), None
                if not url:
                    break
        return out

    async def get_event(self, event_id: str) -> dict[str, Any]:
        st = get_settings()
        if not re.fullmatch(r"[A-Za-z0-9_\-=+/.]{1,400}", event_id):
            raise ProviderError(self.provider, "invalid event id", 400)
        if self.provider == "google":
            e = await call("google", "GET", f"{st.google_api_url}/calendar/v3/calendars/primary/events/{event_id}",
                           token=self.token)
            ev = _google_event(e)
        else:
            e = await call("microsoft", "GET", f"{st.microsoft_graph_url}/me/events/{event_id}", token=self.token,
                           headers={"Prefer": 'outlook.timezone="UTC", outlook.body-content-type="text"'})
            ev = _graph_event(e)
        if ev is None:
            raise ProviderError(self.provider, "that event is cancelled or lasts all day", 400)
        return ev

    async def busy(self, emails: list[str], start: datetime, end: datetime) -> list[tuple[datetime, datetime]]:
        """Busy intervals of every attendee. Calendars the account may not read count as unknown (ignored)."""
        st = get_settings()
        out: list[tuple[datetime, datetime]] = []
        if not emails:
            return out
        if self.provider == "google":
            body = await call("google", "POST", f"{st.google_api_url}/calendar/v3/freeBusy", token=self.token,
                              json={"timeMin": iso(start), "timeMax": iso(end), "items": [{"id": e} for e in emails]})
            for cal in (body.get("calendars") or {}).values():
                out += [(_parse_dt(b["start"]), _parse_dt(b["end"])) for b in cal.get("busy", [])]
        else:
            fmt = "%Y-%m-%dT%H:%M:%S"
            body = await call("microsoft", "POST", f"{st.microsoft_graph_url}/me/calendar/getSchedule",
                              token=self.token, headers={"Prefer": 'outlook.timezone="UTC"'},
                              json={"schedules": emails, "availabilityViewInterval": 15,
                                    "startTime": {"dateTime": start.astimezone(timezone.utc).strftime(fmt),
                                                  "timeZone": "UTC"},
                                    "endTime": {"dateTime": end.astimezone(timezone.utc).strftime(fmt),
                                                "timeZone": "UTC"}})
            for sched in body.get("value", []):
                for item in sched.get("scheduleItems", []):
                    if item.get("status", "busy") in ("free", "workingElsewhere"):
                        continue
                    out.append((_parse_dt(item["start"]["dateTime"], item["start"].get("timeZone")),
                                _parse_dt(item["end"]["dateTime"], item["end"].get("timeZone"))))
        return out

    async def create_event(self, *, title: str, text: str, start: datetime, end: datetime, attendees: list[str],
                           link: str) -> dict[str, Any]:
        st = get_settings()
        if self.provider == "google":
            body = await call("google", "POST", f"{st.google_api_url}/calendar/v3/calendars/primary/events",
                              token=self.token, params={"sendUpdates": "all", "conferenceDataVersion": 1},
                              json={"summary": title, "description": f"{text}\n\nOpen in Extensyv: {link}",
                                    "start": {"dateTime": iso(start), "timeZone": "UTC"},
                                    "end": {"dateTime": iso(end), "timeZone": "UTC"},
                                    "attendees": [{"email": a} for a in attendees],
                                    "source": {"title": "Extensyv", "url": link},
                                    "conferenceData": {"createRequest": {
                                        "requestId": uuid.uuid4().hex,
                                        "conferenceSolutionKey": {"type": "hangoutsMeet"}}}})
            return {"event_id": body["id"], "url": body.get("htmlLink")}
        fmt = "%Y-%m-%dT%H:%M:%S"
        content = "".join(f"<p>{html.escape(line)}</p>" for line in text.splitlines() if line.strip())
        content += f'<p><a href="{html.escape(link)}">Open in Extensyv</a></p>'
        body = await call("microsoft", "POST", f"{st.microsoft_graph_url}/me/events", token=self.token,
                          json={"subject": title, "body": {"contentType": "HTML", "content": content},
                                "start": {"dateTime": start.astimezone(timezone.utc).strftime(fmt), "timeZone": "UTC"},
                                "end": {"dateTime": end.astimezone(timezone.utc).strftime(fmt), "timeZone": "UTC"},
                                "attendees": [{"emailAddress": {"address": a}, "type": "required"} for a in attendees],
                                "isOnlineMeeting": True, "onlineMeetingProvider": "teamsForBusiness",
                                "allowNewTimeProposals": True})
        return {"event_id": body["id"], "url": body.get("webLink")}


async def calendar_for(conn_id: str, provider: str) -> Calendar:
    return Calendar(provider, await connections.access_token(conn_id))


def personal_connection(s: Session, org_id: str, user_id: str, provider: str | None):  # noqa: ANN201
    for p in ([provider] if provider else ["google", "microsoft"]):
        conn = connections.active(s, org_id, p, user_id)
        if conn:
            return conn
    raise NotConnected("Connect your Google or Microsoft calendar first")


# ----------------------------------------------------------------------------------------------- scoring
BULLET = re.compile(r"^(?:[-*\u2022\u25aa\u25cf]|\d{1,2}[.)]|[a-z][.)])\s+(.+)$", re.I)


def _agenda_lines(text: str) -> list[str]:
    lines = []
    for raw in text.splitlines():
        m = BULLET.match(raw.strip())
        if m:
            lines.append(m.group(1).strip()[:200])
    return lines[:12]


def has_agenda(text: str) -> bool:
    return len(_agenda_lines(text)) >= 2 or bool(re.search(r"(?im)^\s*agenda\b", text or ""))


def score(ev: dict[str, Any], org_domains: set[str]) -> dict[str, Any]:
    """0-100: how well this meeting suits an asynchronous Extensyv, with the reasons that moved the score."""
    title = ev["title"].lower()
    minutes = int((ev["end"] - ev["start"]).total_seconds() // 60) if ev.get("end") else 0
    n = len(ev["attendees"])
    points, reasons = 0, []
    if n >= 3:
        points += 25
        reasons.append(f"{n} attendees")
    elif n <= 1:
        points -= 30
        reasons.append("no other attendees")
    words = [k for k in KEYWORDS if k in title]
    if words:
        points += 20
        reasons.append(f'title suggests a decision or status meeting ("{words[0]}")')
    if ev.get("recurring") and (words or n >= 3):
        points += 15
        reasons.append("recurring status/update meeting")
    if has_agenda(ev.get("description", "")):
        points += 20
        reasons.append("has an agenda")
    if 0 < minutes <= 60:
        points += 15
        reasons.append(f"{minutes} min (60 or less)")
    elif minutes > 60:
        points -= 15
        reasons.append(f"{minutes} min is long: probably a working session")
    bad = [k for k in NEGATIVE if k in title]
    if bad:
        points -= 40
        reasons.append(f'"{bad[0]}" needs people in the room')
    external = [a for a in ev["attendees"] if org_domains and a.split("@")[-1] not in org_domains]
    if external:
        points -= 10
        reasons.append(f"{len(external)} external guest(s)")
    value = max(0, min(100, points))
    return {"score": value, "could_be_extensyv": value >= THRESHOLD, "reasons": reasons,
            "reason": "; ".join(reasons) or "no signals", "minutes": minutes}


FORMAT_RULES: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("retro", re.compile(r"\bretro(spective)?s?\b|post[- ]?mortem|lessons learn", re.I), "a retrospective"),
    ("brainstorm", re.compile(r"\bbrainstorm|\bideas?\b|ideation", re.I), "collects ideas"),
    ("alignment", re.compile(r"\bkick[- ]?off\b|\balignment\b|\balign\b", re.I), "a kickoff / alignment meeting"),
    ("learning", re.compile(r"\btraining\b|\bworkshop\b|\bwebinar\b|\btutorial\b|\bboot ?camp\b|\bonboarding\b|"
                            r"\borientation\b|\bteach\b|\bwalk\s+(?:the\s+\w+\s+)?through\b|capacitaci[oó]n|\btaller\b", re.I),
     "a training session or workshop"),
    ("decision", re.compile(r"\bdecid|\bdecision|\bapprov|\bchoos|\bchoice\b|go/no[- ]go|sign[- ]?off", re.I),
     "asks for a decision"),
)
STATUS_WORDS = re.compile(r"stand[- ]?up|\bsync\b|status|weekly|daily|check[- ]?in|\bupdate\b", re.I)


def suggest_format(ev: dict[str, Any]) -> tuple[str, str]:
    """The Extensyv format an invite looks like, with the reason: retro, brainstorm, alignment (kickoffs), learning (a training session or workshop), decision
    (decide / approve / choose in the title or description), status (recurring standups and syncs), else decision."""
    title, text = ev.get("title", ""), f"{ev.get('title', '')}\n{ev.get('description', '')}"
    for fmt, pattern, why in FORMAT_RULES:
        if pattern.search(title):
            return fmt, f"the title says it is {why}"
    if STATUS_WORDS.search(title) and ev.get("recurring"):
        return "status", "a recurring standup / sync"
    for fmt, pattern, why in FORMAT_RULES:
        if pattern.search(text):
            return fmt, f"the description says it {why}" if fmt == "decision" else f"the description mentions {why}"
    if STATUS_WORDS.search(title):
        return "status", "a status / sync meeting"
    return "decision", "default: a meeting that should end with a decision"


def _org_members(s: Session, org_id: str) -> dict[str, User]:
    rows = s.exec(select(User).where(Membership.org_id == org_id, Membership.user_id == User.id,
                                     Membership.status == "active", User.status == "active")).all()
    return {u.email.lower(): u for u in rows if u.email}


def _event_out(ev: dict[str, Any]) -> dict[str, Any]:
    return {"provider": ev["provider"], "event_id": ev["event_id"], "title": ev["title"], "start": iso(ev["start"]),
            "end": iso(ev["end"]), "attendee_count": len(ev["attendees"]), "recurring": ev["recurring"],
            "has_agenda": has_agenda(ev.get("description", "")), "web_link": ev.get("web_link")}


async def upcoming(s: Session, org_id: str, user_id: str, provider: str | None = None) -> list[dict[str, Any]]:
    conn = personal_connection(s, org_id, user_id, provider)
    cal = await calendar_for(conn.id, conn.provider)
    now = utcnow()
    events = await cal.list_events(now, now + timedelta(days=HORIZON_DAYS))
    domains = {e.split("@")[-1] for e in _org_members(s, org_id)}
    out = []
    for ev in events:
        if ev["start"] and ev["start"] >= now - timedelta(minutes=5):
            out.append({**_event_out(ev), **score(ev, domains), "suggested_format": suggest_format(ev)[0]})
    return out


async def convert(s: Session, org_id: str, user_id: str, provider: str, event_id: str,
                  fmt: str | None = None) -> dict[str, Any]:
    """A draft Extensyv for the Setup screen. Invitees are attendees who are members of the organization."""
    conn = personal_connection(s, org_id, user_id, provider)
    cal = await calendar_for(conn.id, conn.provider)
    ev = await cal.get_event(event_id)
    members = _org_members(s, org_id)
    me = s.get(User, user_id)
    invitees, unmatched = [], []
    for email in ev["attendees"]:
        u = members.get(email)
        if u is None:
            unmatched.append(email)
        elif u.id != user_id:
            invitees.append({"user_id": u.id, "name": u.name, "email": u.email, "authority_level": "consulted"})
    desc = ev.get("description", "")
    agenda = _agenda_lines(desc)
    prose = [ln.strip() for ln in desc.splitlines()
             if ln.strip() and not BULLET.match(ln.strip()) and not re.match(r"(?i)^agenda\b", ln.strip())]
    objective = prose[0][:500] if prose else f"Settle what \"{ev['title']}\" was meant to decide, without the meeting."
    sc = score(ev, {e.split("@")[-1] for e in members})
    suggested, why = suggest_format(ev)
    return {"title": ev["title"][:200], "objective": objective, "agenda": agenda or [ev["title"][:200]],
            "start_time": iso(ev["start"]), "duration_minutes": max(1, sc["minutes"] or 30),
            "invitees": invitees, "unmatched_attendees": unmatched, "format": fmt or suggested,
            "suggested_format": suggested, "format_reason": why, "decisions": [],
            "owner_id": me.id if me else user_id,
            "source": {"provider": conn.provider, "event_id": ev["event_id"], "web_link": ev.get("web_link")},
            "score": sc}


# ----------------------------------------------------------------------------------------------- free slots
def _zone(name: str | None) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except Exception:  # noqa: BLE001
        return ZoneInfo("UTC")


def booking_window(now: datetime, tz: ZoneInfo, working_days: int = 3) -> tuple[datetime, datetime]:
    """From one hour from now to the end of the third working day (Mon-Fri 09:00-17:00 in `tz`)."""
    start = now + timedelta(hours=1)
    start = start.replace(minute=(start.minute // 15) * 15, second=0, microsecond=0) + timedelta(minutes=15)
    local: date = start.astimezone(tz).date()
    counted, day = 0, local
    while True:
        if day.weekday() < 5 and datetime.combine(day, WORK_END, tz) > start:
            counted += 1
            if counted == working_days:
                return start, datetime.combine(day, WORK_END, tz).astimezone(timezone.utc)
        day += timedelta(days=1)


def find_slots(busy: list[tuple[datetime, datetime]], start: datetime, end: datetime, minutes: int, tz: ZoneInfo,
               count: int = 3, step: int = 15) -> list[tuple[datetime, datetime]]:
    busy = sorted((to_utc(a), to_utc(b)) for a, b in busy if a and b)
    found: list[tuple[datetime, datetime]] = []
    t = start
    length = timedelta(minutes=minutes)
    while t + length <= end and len(found) < count:
        local = t.astimezone(tz)
        day_start = datetime.combine(local.date(), WORK_START, tz)
        day_end = datetime.combine(local.date(), WORK_END, tz)
        if local.weekday() >= 5 or local + length > day_end:
            t = (datetime.combine(local.date() + timedelta(days=1), WORK_START, tz)).astimezone(timezone.utc)
            continue
        if local < day_start:
            t = day_start.astimezone(timezone.utc)
            continue
        clash = next((b for b in busy if b[0] < t + length and b[1] > t), None)
        if clash:
            t = max(t + timedelta(minutes=step), clash[1])
            continue
        found.append((t, t + length))
        t = t + length + timedelta(minutes=30)  # spread the alternatives out
    return found


def resolve_calendar(s: Session, org_id: str, owner_id: str | None):  # noqa: ANN201
    """The calendar a booking uses: the organizer's personal connection, else the organization's."""
    row = connections.org_settings(s, org_id)
    order = [row.calendar_provider] if row.calendar_provider else ["google", "microsoft"]
    for p in order:
        if owner_id:
            conn = connections.active(s, org_id, p, owner_id)
            if conn:
                return conn, row
    for p in order:
        conn = connections.active(s, org_id, p, ORG_OWNER)
        if conn:
            return conn, row
    raise NotConnected("no calendar connection for this organization")


async def availability(conn_id: str, provider: str, emails: list[str], minutes: int, tz_name: str,
                       count: int = 3) -> list[tuple[datetime, datetime]]:
    tz = _zone(tz_name)
    start, end = booking_window(utcnow(), tz)
    cal = await calendar_for(conn_id, provider)
    busy = await cal.busy(emails, start, end)
    return find_slots(busy, start, end, minutes, tz, count=count)
