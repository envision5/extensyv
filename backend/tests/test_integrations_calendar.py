"""Integrations: calendar conversion scoring, live-meeting booking, the find_meeting_slot tool and file import,
against fake Google and Microsoft APIs."""
from __future__ import annotations

import asyncio
import sys
import time
import types
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlmodel import select

from app.db import session_scope
from app.integrations import calendar, connections
from app.models import EmailOutbox, IntegrationJob
from app.services import hooks
from app.util import iso, utcnow
from tests.conftest import h

from .test_integrations_fakes import ORG, body, connect, fake, run_jobs  # noqa: F401

UTC = timezone.utc


def _gevent(eid: str, title: str, start: datetime, minutes: int, attendees: list[str], description: str = "",
            recurring: bool = False) -> dict:
    e = {"id": eid, "summary": title, "description": description, "htmlLink": f"https://calendar.google.com/{eid}",
         "start": {"dateTime": iso(start)}, "end": {"dateTime": iso(start + timedelta(minutes=minutes))},
         "attendees": [{"email": a} for a in attendees], "organizer": {"email": attendees[0]}}
    if recurring:
        e["recurringEventId"] = f"{eid}-series"
    return e


def test_could_be_a_extensyv_scoring_explains_itself():
    start = datetime(2026, 12, 1, 9, tzinfo=UTC)
    standup = calendar._google_event(_gevent(
        "e1", "Weekly ops sync", start, 30, ["alice@acme.example", "bob@acme.example", "carol@acme.example"],
        "Agenda:\n- Vendor status\n- Decide the carrier", recurring=True))
    s = calendar.score(standup, {"acme.example"})
    assert s["could_be_extensyv"] and s["score"] >= 80
    assert any("3 attendees" in r for r in s["reasons"]) and "has an agenda" in s["reasons"]
    assert "recurring status/update meeting" in s["reasons"] and "30 min (60 or less)" in s["reasons"]
    lunch = calendar._google_event(_gevent("e2", "Lunch 1:1", start, 60, ["alice@acme.example", "bob@acme.example"]))
    low = calendar.score(lunch, {"acme.example"})
    assert not low["could_be_extensyv"] and any("needs people in the room" in r for r in low["reasons"])
    workshop = calendar._google_event(_gevent("e3", "Planning", start, 180, ["a@acme.example", "b@acme.example",
                                                                            "c@partner.example"]))
    w = calendar.score(workshop, {"acme.example"})
    assert any("long" in r for r in w["reasons"]) and any("external" in r for r in w["reasons"])
    assert calendar._google_event({"id": "x", "start": {"date": "2026-12-01"}, "end": {"date": "2026-12-02"}}) is None


def test_suggested_format_from_title_description_and_recurrence():
    start = datetime(2026, 12, 1, 9, tzinfo=UTC)
    people = ["alice@acme.example", "bob@acme.example", "carol@acme.example"]

    def fmt(title: str, description: str = "", recurring: bool = False) -> str:
        return calendar.suggest_format(calendar._google_event(_gevent("e", title, start, 30, people, description,
                                                                      recurring)))[0]
    assert fmt("Daily standup", recurring=True) == "status"
    assert fmt("Weekly ops sync", "Agenda:\n- Vendor status", recurring=True) == "status"
    assert fmt("Weekly ops sync", "Please approve the carrier", recurring=False) == "decision"
    assert fmt("Vendor review", "We need to choose a carrier") == "decision"
    assert fmt("Approve Q1 budget", recurring=True) == "decision"
    assert fmt("Brainstorm: launch ideas") == "brainstorm"
    assert fmt("Product session", "Bring your ideas for the offsite") == "brainstorm"
    assert fmt("Sprint 42 retro", recurring=True) == "retro"
    assert fmt("Project Atlas kickoff") == "alignment"
    assert fmt("Catch up") == "decision"


def test_upcoming_meetings_and_convert_an_invite(client, people, fake):
    soon = utcnow().replace(microsecond=0) + timedelta(days=1)
    fake.json("GET", r"https://www\.googleapis\.com/calendar/v3/calendars/primary/events", {"items": [
        _gevent("g1", "Q4 vendor review", soon, 45, ["alice@acme.example", "bob@acme.example", "carol@acme.example"],
                "<p>Agenda</p><ul><li>Acme renewal</li><li>Carriers</li></ul>", recurring=True),
        _gevent("g2", "Coffee", soon + timedelta(hours=2), 30, ["alice@acme.example"]),
        {"id": "g3", "summary": "Offsite", "start": {"date": "2026-12-03"}, "end": {"date": "2026-12-04"}}]})
    # nothing connected: an empty list, not an error (a 409 here was logged to the console on every page that asks)
    not_connected = client.get("/api/integrations/calendar/upcoming", headers=h("alice"))
    assert not_connected.status_code == 200 and not_connected.json() == []
    # converting an event still needs a connection and still says so
    assert client.post("/api/integrations/calendar/convert", json={"provider": "google", "event_id": "g1"},
                       headers=h("alice")).status_code == 409
    connect("google", "alice")
    r = client.get("/api/integrations/calendar/upcoming", headers=h("alice"))
    assert r.status_code == 200, r.text
    events = {e["event_id"]: e for e in r.json()}
    assert set(events) == {"g1", "g2"}  # all-day events are not meetings
    assert events["g1"]["could_be_extensyv"] and events["g1"]["has_agenda"] and "agenda" in events["g1"]["reason"]
    assert not events["g2"]["could_be_extensyv"]
    req = fake.find("GET", "calendars/primary/events")[0]
    assert req.url.params["singleEvents"] == "true" and req.headers["authorization"] == "Bearer access-1"

    fake.json("GET", r"https://graph\.microsoft\.com/v1\.0/me/events/AAMk-1", {
        "id": "AAMk-1", "subject": "Q1 planning review", "type": "occurrence", "webLink": "https://outlook/AAMk-1",
        "body": {"contentType": "text", "content": "Decide the Q1 budget split.\nAgenda:\n1. Budget\n2. Hiring"},
        "start": {"dateTime": "2026-12-02T10:00:00.0000000", "timeZone": "UTC"},
        "end": {"dateTime": "2026-12-02T10:45:00.0000000", "timeZone": "UTC"},
        "attendees": [{"emailAddress": {"address": a}, "type": "required"} for a in
                      ("Alice@acme.example", "bob@acme.example", "carol@acme.example", "x@other.example")]
        + [{"emailAddress": {"address": "room1@acme.example"}, "type": "resource"}],
        "organizer": {"emailAddress": {"address": "alice@acme.example"}}})
    connect("microsoft", "alice")
    r = client.post("/api/integrations/calendar/convert", headers=h("alice"),
                    json={"provider": "microsoft", "event_id": "AAMk-1"})
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["suggested_format"] == "decision" and "decision" in d["format_reason"]  # "Decide ..." in the body
    assert "suggested_format" in events["g1"]
    assert d["title"] == "Q1 planning review" and d["objective"] == "Decide the Q1 budget split."
    assert d["agenda"] == ["Budget", "Hiring"] and d["start_time"] == "2026-12-02T10:00:00Z"
    assert d["duration_minutes"] == 45 and d["format"] == "decision"
    assert [i["user_id"] for i in d["invitees"]] == ["bob", "carol"]  # alice is the owner; rooms are ignored
    assert d["unmatched_attendees"] == ["x@other.example"] and d["source"]["web_link"] == "https://outlook/AAMk-1"
    assert 'outlook.timezone="UTC"' in fake.find("GET", "me/events/AAMk-1")[0].headers["prefer"]
    assert client.post("/api/integrations/calendar/convert", headers=h("bob"),
                       json={"provider": "microsoft", "event_id": "AAMk-1"}).status_code == 409


def test_free_slot_search_respects_working_hours_and_weekends():
    berlin = ZoneInfo("Europe/Berlin")
    monday = datetime(2026, 11, 30, 7, 0, tzinfo=UTC)  # 08:00 in Berlin
    start, end = calendar.booking_window(monday, berlin)
    assert start == datetime(2026, 11, 30, 8, 15, tzinfo=UTC)
    assert end.astimezone(berlin) == datetime(2026, 12, 2, 17, 0, tzinfo=berlin)  # end of the third working day
    busy = [(datetime(2026, 11, 30, 8, 0, tzinfo=UTC), datetime(2026, 11, 30, 10, 10, tzinfo=UTC))]
    slots = calendar.find_slots(busy, start, end, 30, berlin)
    assert slots[0][0].astimezone(berlin) == datetime(2026, 11, 30, 11, 10, tzinfo=berlin)
    friday = datetime(2026, 12, 4, 15, 30, tzinfo=UTC)  # 16:30 Berlin on a Friday
    s2, e2 = calendar.booking_window(friday, berlin)
    first = calendar.find_slots([], s2, e2, 60, berlin)[0][0].astimezone(berlin)
    assert first == datetime(2026, 12, 7, 9, 0, tzinfo=berlin)  # Monday morning
    assert e2.astimezone(berlin).date() == datetime(2026, 12, 9).date()


def test_live_meeting_request_books_a_free_slot(client, demo, fake):
    win_start, _ = calendar.booking_window(utcnow(), ZoneInfo("UTC"))
    seen = {}

    @fake.on("POST", r"https://www\.googleapis\.com/calendar/v3/freeBusy")
    def freebusy(r):
        seen["items"] = sorted(i["id"] for i in body(r)["items"])
        busy = {"start": iso(win_start - timedelta(hours=1)), "end": iso(win_start + timedelta(hours=26))}
        return {"calendars": {"bob@acme.example": {"busy": [busy]}, "alice@acme.example": {"busy": []}}}

    @fake.on("POST", r"https://www\.googleapis\.com/calendar/v3/calendars/primary/events")
    def insert(r):
        seen["event"], seen["params"] = body(r), dict(r.url.params)
        return {"id": "evt-1", "htmlLink": "https://calendar.google.com/evt-1"}
    connect("google", account_id="ops@acme.example")
    with session_scope() as s:
        connections.update_settings(s, ORG, "alice", {"calendar_provider": "google", "timezone": "UTC"})
    acme = demo["decisions"]["Acme renewal"]
    hooks.emit("live_meeting_requested", extensyv_id=demo["id"], decision_id=acme["id"],
               reason="The agents are split on the term length", suggested_minutes=30,
               attendee_ids=["alice", "bob", "carol"], agenda=["Term length", "Exit clause"])
    assert run_jobs() == 1
    assert seen["items"] == ["alice@acme.example", "bob@acme.example", "carol@acme.example"]
    ev = seen["event"]
    start = datetime.fromisoformat(ev["start"]["dateTime"].replace("Z", "+00:00"))
    assert start >= win_start + timedelta(hours=26)  # after Bob's busy block
    assert start.weekday() < 5 and 9 <= start.hour < 17
    assert ev["summary"] == "Live discussion: Acme renewal" and "- Exit clause" in ev["description"]
    assert f"http://localhost:5173/extensyvs/{demo['id']}" in ev["description"]
    assert sorted(a["email"] for a in ev["attendees"]) == seen["items"]
    assert seen["params"]["sendUpdates"] == "all" and seen["params"]["conferenceDataVersion"] == "1"
    ledger = client.get(f"/api/extensyvs/{demo['id']}/ledger", headers=h("alice")).json()
    booked = next(e for e in ledger if e["event_type"] == "live_meeting_booked")
    assert booked["payload"]["event_id"] == "evt-1" and booked["decision_id"] == acme["id"]
    with session_scope() as s:
        mails = s.exec(select(EmailOutbox).where(EmailOutbox.subject.startswith("Booked:"))).all()
        assert sorted(m.to_email for m in mails) == seen["items"]
    run_jobs()  # nothing is booked twice
    assert len(fake.find("POST", "calendars/primary/events")) == 1


def test_outlook_get_schedule_and_no_slot(client, demo, fake):
    seen = {}

    @fake.on("POST", r"https://graph\.microsoft\.com/v1\.0/me/calendar/getSchedule")
    def schedule(r):
        seen["body"] = body(r)
        fmt = "%Y-%m-%dT%H:%M:%S.0000000"
        return {"value": [{"scheduleId": e, "scheduleItems": [
            {"status": "busy", "start": {"dateTime": (utcnow() - timedelta(days=1)).strftime(fmt), "timeZone": "UTC"},
             "end": {"dateTime": (utcnow() + timedelta(days=9)).strftime(fmt), "timeZone": "UTC"}}]}
            for e in seen["body"]["schedules"]]}
    connect("microsoft", account_id="ops")
    with session_scope() as s:
        connections.update_settings(s, ORG, "alice", {"calendar_provider": "microsoft"})
    hooks.emit("live_meeting_requested", extensyv_id=demo["id"], decision_id=None, reason="", suggested_minutes=45,
               attendee_ids=["alice", "bob"], agenda="Budget")
    run_jobs()
    assert seen["body"]["schedules"] == ["alice@acme.example", "bob@acme.example"]
    assert seen["body"]["startTime"]["timeZone"] == "UTC" and seen["body"]["availabilityViewInterval"] == 15
    with session_scope() as s:
        job = s.exec(select(IntegrationJob).where(IntegrationJob.kind == "book_meeting")).one()
        assert job.status == "skipped" and "no common free slot" in job.last_error
    types_ = [e["event_type"] for e in client.get(f"/api/extensyvs/{demo['id']}/ledger", headers=h("alice")).json()]
    assert "live_meeting_unbooked" in types_ and not fake.find("POST", "/me/events")


def test_find_meeting_slot_tool_is_read_only(client, demo, fake):
    from app.agents import mcp_tools
    from app.agents.agent_token import AgentScope
    from app.agents.tools_integrations import find_meeting_slot
    seen = {}

    @fake.on("POST", r"https://www\.googleapis\.com/calendar/v3/freeBusy")
    def freebusy(r):
        seen["items"] = sorted(i["id"] for i in body(r)["items"])
        return {"calendars": {}}
    acme = demo["decisions"]["Acme renewal"]
    scope = AgentScope(org_id=ORG, extensyv_id=demo["id"], decision_id=acme["id"], user_id="bob",
                       expires=int(time.time()) + 600)
    token = mcp_tools.current_scope.set(scope)
    try:
        with pytest.raises(mcp_tools.ToolError, match="no calendar connection"):
            asyncio.run(find_meeting_slot(["Alice"], 30))
        connect("google", account_id="ops@acme.example")
        out = asyncio.run(find_meeting_slot(["Alice", "Carol Okafor", "Zed"], 30))
    finally:
        mcp_tools.current_scope.reset(token)
    assert seen["items"] == ["alice@acme.example", "bob@acme.example", "carol@acme.example"]
    assert len(out["slots"]) == 3 and out["unresolved"] == ["Zed"]
    assert set(out["attendees"]) == {"Alice Chen", "Carol Okafor", "Bob Rivera"}
    assert not fake.find("POST", "calendars/primary/events")  # never books
    server = mcp_tools.build_server()
    names = {t.name for t in asyncio.run(server.list_tools())}
    assert "find_meeting_slot" in names


def _knowledge(monkeypatch) -> list[dict]:
    calls: list[dict] = []

    def ingest(s, **kw):  # noqa: ANN001
        calls.append(kw)
        return types.SimpleNamespace(id=f"doc-{len(calls)}")
    try:
        from app.services import knowledge
        monkeypatch.setattr(knowledge, "ingest", ingest)
    except ImportError:
        mod = types.ModuleType("app.services.knowledge")
        mod.ingest = ingest
        monkeypatch.setitem(sys.modules, "app.services.knowledge", mod)
        import app.services
        monkeypatch.setattr(app.services, "knowledge", mod, raising=False)
    return calls


def test_files_search_and_import_into_a_extensyv(client, demo, fake, monkeypatch):
    calls = _knowledge(monkeypatch)
    g = r"https://www\.googleapis\.com/drive/v3/files"
    fake.json("GET", g, {"files": [{"id": "doc-1", "name": "Budget", "mimeType": "application/vnd.google-apps.document",
                                    "webViewLink": "https://docs.google.com/doc-1"}]})

    @fake.on("GET", g + r"/doc-1")
    def doc_meta(r):
        return {"id": "doc-1", "name": "Budget", "mimeType": "application/vnd.google-apps.document",
                "webViewLink": "https://docs.google.com/doc-1"}
    fake.on("GET", g + r"/doc-1/export")(lambda r: httpx.Response(200, content=f"exported {r.url.params['mimeType']}"
                                                                   .encode()))

    @fake.on("GET", g + r"/pdf-1")
    def pdf(r):
        if r.url.params.get("alt") == "media":
            return httpx.Response(200, content=b"%PDF-1.4 quote")
        return {"id": "pdf-1", "name": "Quote.pdf", "mimeType": "application/pdf", "size": "14"}
    connect("google", "alice")
    r = client.get("/api/integrations/files", params={"provider": "google", "q": "bud'get"}, headers=h("alice"))
    assert r.status_code == 200 and r.json()[0]["file_id"] == "doc-1"
    assert "name contains 'bud\\'get'" in fake.find("GET", "drive/v3/files")[0].url.params["q"]  # quoted safely

    r = client.post("/api/integrations/files/import", headers=h("alice"),
                    json={"provider": "google", "file_ids": ["doc-1", "pdf-1"], "extensyv_id": demo["id"],
                          "visibility": "extensyv"})
    assert r.status_code == 200, r.text
    assert r.json()["imported"] == 2
    assert [c["filename"] for c in calls] == ["Budget.txt", "Quote.pdf"]
    assert calls[0]["content"] == b"exported text/plain" and calls[0]["mime"] == "text/plain"
    assert calls[0]["org_id"] == ORG and calls[0]["owner_id"] == "alice" and calls[0]["extensyv_id"] == demo["id"]
    assert calls[0]["source"] == "google_drive" and calls[0]["source_ref"] == "https://docs.google.com/doc-1"
    assert calls[1]["content"] == b"%PDF-1.4 quote" and calls[0]["visibility"] == "extensyv"
    client.post("/api/integrations/files/import", headers=h("alice"), json={
        "provider": "google", "file_ids": ["doc-1"], "extensyv_id": demo["id"], "export_as": "application/pdf"})
    assert calls[-1]["filename"] == "Budget.pdf" and calls[-1]["mime"] == "application/pdf"

    # SharePoint / OneDrive: the content endpoint redirects to a pre-authenticated download URL
    m = r"https://graph\.microsoft\.com/v1\.0/drives/drive-1/items/item-1"
    fake.json("GET", m, {"id": "item-1", "name": "Spec.docx", "size": 9, "webUrl": "https://acme.sharepoint.com/Spec",
                         "parentReference": {"driveId": "drive-1", "driveType": "documentLibrary"},
                         "file": {"mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"}})
    fake.on("GET", m + r"/content")(lambda r: httpx.Response(
        302, headers={"Location": "https://acme.sharepoint.com/download/item-1?tempauth=x"}))
    fake.on("GET", r"https://acme\.sharepoint\.com/download/item-1")(lambda r: httpx.Response(200, content=b"DOCX"))
    fake.json("GET", r"https://graph\.microsoft\.com/v1\.0/sites/site-1/drive/root/search\(q='spec'\)",
              {"value": [{"id": "item-1", "name": "Spec.docx", "parentReference": {"driveId": "drive-1"},
                          "file": {"mimeType": "x"}}]})
    connect("microsoft", "alice")
    found = client.get("/api/integrations/files", params={"provider": "microsoft", "q": "spec", "site_id": "site-1"},
                       headers=h("alice")).json()
    assert found[0]["file_id"] == "drive-1!item-1"
    r = client.post("/api/integrations/files/import", headers=h("alice"), json={
        "provider": "microsoft", "file_ids": ["drive-1!item-1"], "extensyv_id": demo["id"]})
    assert r.json()["results"][0]["status"] == "imported"
    assert calls[-1]["content"] == b"DOCX" and calls[-1]["source"] == "sharepoint"
    download = fake.find("GET", "acme.sharepoint.com/download")[0]
    assert "authorization" not in download.headers  # the token is not sent to the redirect target

    # only participants, only with their own connection, only configured providers
    assert client.post("/api/integrations/files/import", headers=h("dana"), json={
        "provider": "google", "file_ids": ["doc-1"], "extensyv_id": demo["id"]}).status_code == 404
    assert client.post("/api/integrations/files/import", headers=h("bob"), json={
        "provider": "google", "file_ids": ["doc-1"], "extensyv_id": demo["id"]}).status_code == 409
    with session_scope() as s:
        connections.update_settings(s, ORG, "alice", {"files_providers": ["microsoft"]})
    assert client.get("/api/integrations/files", params={"provider": "google"}, headers=h("alice")).status_code == 409


def test_file_import_through_the_real_knowledge_service(client, demo, fake):
    knowledge = pytest.importorskip("app.services.knowledge")
    if not hasattr(knowledge, "ingest"):
        pytest.skip("knowledge.ingest is not available")
    from app.models import Document
    g = r"https://www\.googleapis\.com/drive/v3/files/doc-7"
    fake.json("GET", g, {"id": "doc-7", "name": "Carrier notes", "mimeType": "application/vnd.google-apps.document",
                         "webViewLink": "https://docs.google.com/doc-7"})
    fake.on("GET", g + r"/export")(lambda r: httpx.Response(200, content=b"LogiCo offers a 24 month volume discount."))
    connect("google", "alice")
    r = client.post("/api/integrations/files/import", headers=h("alice"), json={
        "provider": "google", "file_ids": ["doc-7"], "extensyv_id": demo["id"], "visibility": "extensyv"})
    assert r.status_code == 200 and r.json()["results"][0]["status"] == "imported", r.text
    with session_scope() as s:
        doc = s.get(Document, r.json()["results"][0]["document_id"])
        assert doc.extensyv_id == demo["id"] and doc.source == "google_drive" and doc.org_id == ORG
    bad = client.post("/api/integrations/files/import", headers=h("alice"), json={
        "provider": "google", "file_ids": ["doc-7"], "extensyv_id": demo["id"], "visibility": "everyone"})
    assert bad.json()["results"][0]["status"] == "failed" and "visibility" in bad.json()["results"][0]["error"]


def test_file_import_skips_when_knowledge_is_absent(client, demo, fake, monkeypatch):
    mod = types.ModuleType("app.services.knowledge")  # a knowledge module without ingest()
    monkeypatch.setitem(sys.modules, "app.services.knowledge", mod)
    import app.services
    monkeypatch.setattr(app.services, "knowledge", mod, raising=False)
    connect("google", "alice")
    r = client.post("/api/integrations/files/import", headers=h("alice"), json={
        "provider": "google", "file_ids": ["doc-1"], "extensyv_id": demo["id"]})
    assert r.status_code == 200 and r.json()["results"][0]["status"] == "skipped"
