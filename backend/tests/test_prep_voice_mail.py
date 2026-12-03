"""Prep, beyond typing: speaking and listening, and mail the person chose to share. Providers are fakes."""
from __future__ import annotations
import base64
import json
from datetime import datetime, timedelta, timezone
import httpx
import pytest
from sqlmodel import select
from app import speech
from app.config import get_settings
from app.db import session_scope
from app.models import AuditEvent, IntegrationConnection, IntegrationOAuthState, PrepSession
from tests.conftest import h
from tests.test_integrations_fakes import Fake, connect, fake  # noqa: F401  (the fake provider APIs)
from tests.test_prep import ans, start
@pytest.fixture
def fresh(client, demo):
    from app.demo_data import extensyv_payload
    r = client.post("/api/extensyvs", json=extensyv_payload(datetime.now(timezone.utc) + timedelta(hours=30)), headers=h("alice"))
    assert r.status_code == 201
    return r.json()["id"]
@pytest.fixture
def mock_speech(monkeypatch):
    monkeypatch.setattr(get_settings(), "speech_provider", "mock")
def voice(client, mid: str, text: str, user: str = "bob", mime: str = "audio/mock", data: bytes | None = None):
    return client.post(f"/api/extensyvs/{mid}/prep/voice", files={"audio": ("a.webm", data if data is not None else text.encode(), mime)}, headers=h(user))
def heard(r) -> str:
    body = r.json()
    assert body["audio"], body
    return base64.b64decode(body["audio"]).decode().removeprefix("MOCKAUDIO:")
# ----------------------------------------------------------------------------------------------- voice
def test_voice_says_plainly_when_the_server_cannot_do_it(client, fresh):
    assert client.get("/api/speech/status", headers=h("bob")).json()["configured"] is False
    start(client, fresh, "bob", "voice")
    r = client.post(f"/api/extensyvs/{fresh}/prep/voice/ask", headers=h("bob"))
    assert r.status_code == 409 and "not set up" in r.json()["detail"] and "type" in r.json()["detail"]
    assert voice(client, fresh, "hello").status_code == 409
    assert client.get(f"/api/extensyvs/{fresh}/prep", headers=h("bob")).json()["voice"] == {"configured": False, "notice_given": False}
def test_the_person_is_told_how_voice_works_before_anything_is_heard(client, fresh, mock_speech):
    s = start(client, fresh, "bob", "voice")
    assert s["voice"] == {"configured": True, "notice_given": False}
    for r in (voice(client, fresh, "no notes"), client.post(f"/api/extensyvs/{fresh}/prep/voice/ask", headers=h("bob"))):
        assert r.status_code == 409 and "go-ahead" in r.json()["detail"]
    assert client.post(f"/api/extensyvs/{fresh}/prep/voice/notice", headers=h("bob")).json()["voice"]["notice_given"] is True
    assert voice(client, fresh, "no notes").status_code == 200
def test_a_spoken_answer_is_the_same_answer_as_a_typed_one(client, fresh, mock_speech):
    start(client, fresh, "bob", "voice")
    client.post(f"/api/extensyvs/{fresh}/prep/voice/notice", headers=h("bob"))
    ask = client.post(f"/api/extensyvs/{fresh}/prep/voice/ask", headers=h("bob")).json()
    assert "anything else I should read" in ask["text"] and base64.b64decode(ask["audio"]).decode() == f"MOCKAUDIO:{ask['text']}"
    r = voice(client, fresh, "No notes, nothing else to read")
    body = r.json()
    assert r.status_code == 200 and body["transcript"] == "No notes, nothing else to read" and body["answered"] == "notes"
    assert "what matters to you in order" in heard(r)  # the next question is spoken back
    r = voice(client, fresh, "flexibility then cost then risk")
    assert r.json()["answered"] == "priorities" and r.json()["session"]["answers"]["priorities"][:3] == ["flexibility", "cost", "risk"]
    r = voice(client, fresh, "I am not sure about that")
    assert r.json()["answered"] is None and heard(r).startswith("I could not use that")
    sess = client.get(f"/api/extensyvs/{fresh}/prep", headers=h("bob")).json()
    assert sess["modes_used"] == ["voice"] and sess["transcript"][0]["via"] == "voice"
    # the audio itself is nowhere: only sealed text is stored
    with session_scope() as s:
        row = s.exec(select(PrepSession).where(PrepSession.user_id == "bob")).one()
        raw = json.dumps([row.plan_sealed, row.answers_sealed, row.transcript_sealed, row.briefing_sealed])
        assert "MOCKAUDIO" not in raw and "flexibility" not in raw
def test_bad_recordings_and_failing_speech_do_not_break_the_conversation(client, fresh, mock_speech, monkeypatch):
    start(client, fresh, "bob", "voice")
    client.post(f"/api/extensyvs/{fresh}/prep/voice/notice", headers=h("bob"))
    assert voice(client, fresh, "x", mime="text/plain").status_code == 422
    assert voice(client, fresh, "", data=b"").status_code in (422, 400)
    assert voice(client, fresh, "x", data=b"a" * (speech.MAX_AUDIO_BYTES + 1)).status_code in (413, 422)
    assert voice(client, fresh, "   ").status_code == 422  # silence
    class Deaf(speech.MockSpeech):
        async def transcribe(self, audio, mime, language=None):
            raise speech.SpeechError("the speech service is down")
    monkeypatch.setattr(speech, "get_provider", lambda st=None, org_id=None: Deaf())
    r = voice(client, fresh, "hello")
    assert r.status_code == 409 and "type instead" in r.json()["detail"]
    class Mute(speech.MockSpeech):
        async def synthesize(self, text, voice=None):
            raise speech.SpeechError("no voice today")
    monkeypatch.setattr(speech, "get_provider", lambda st=None, org_id=None: Mute())
    r = voice(client, fresh, "no notes")
    assert r.status_code == 200 and r.json()["audio"] is None and r.json()["speech_error"] == "no voice today"
    assert r.json()["reply"] and r.json()["session"]["answers"]["notes"] is None  # the answer still counted
def test_voice_is_private_to_the_person(client, fresh, mock_speech):
    start(client, fresh, "bob", "voice")
    assert client.post(f"/api/extensyvs/{fresh}/prep/voice/notice", headers=h("dana")).status_code == 404
    assert voice(client, fresh, "hello", user="dana").status_code == 404
    assert client.post(f"/api/extensyvs/{fresh}/prep/voice/notice", headers=h("carol")).status_code == 404  # carol has no session of her own yet
def test_the_openai_compatible_provider_sends_what_the_api_expects(monkeypatch):
    import asyncio
    seen: list[httpx.Request] = []
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/audio/transcriptions"):
            return httpx.Response(200, json={"text": " flexibility first "})
        if request.url.path.endswith("/audio/speech"):
            return httpx.Response(200, content=b"MP3DATA")
        return httpx.Response(500)
    st = get_settings()
    for k, v in {"speech_provider": "openai", "speech_api_key": "sk-test", "speech_base_url": "https://speech.example.test/v1"}.items():
        monkeypatch.setattr(st, k, v)
    monkeypatch.setattr(speech, "http_factory", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    p = speech.get_provider()
    assert p is not None and p.name == "openai"
    assert asyncio.run(p.transcribe(b"audio", "audio/webm;codecs=opus")) == "flexibility first"
    assert seen[0].headers["authorization"] == "Bearer sk-test" and b'name="model"' in seen[0].content and b"speech.webm" in seen[0].content
    assert asyncio.run(p.synthesize("Hello")) == (b"MP3DATA", "audio/mpeg")
    assert json.loads(seen[1].content) == {"model": "tts-1", "input": "Hello", "voice": "alloy", "response_format": "mp3"}
    monkeypatch.setattr(speech, "http_factory", lambda: httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(401))))
    with pytest.raises(speech.SpeechError, match="HTTP 401"):
        asyncio.run(p.transcribe(b"audio", "audio/webm"))
def test_no_key_means_no_voice(monkeypatch):
    st = get_settings()
    monkeypatch.setattr(st, "speech_provider", "openai")
    monkeypatch.setattr(st, "speech_api_key", "")
    assert speech.get_provider() is None
# ----------------------------------------------------------------------------------------------- mail
def grant_mail(user: str, provider: str = "google") -> str:
    cid = connect(provider, owner_key=user)
    with session_scope() as s:
        c = s.get(IntegrationConnection, cid)
        c.scopes = ["openid", "email", "https://www.googleapis.com/auth/gmail.readonly"] if provider == "google" else ["User.Read", "Mail.Read"]
        s.add(c)
        s.commit()
    return cid
def gmail(fake: Fake, subject: str = "Acme renewal terms", snippet: str = "We can hold the price if you sign for 18 months") -> None:
    fake.json("GET", r"https://www\.googleapis\.com/gmail/v1/users/me/messages", {"messages": [{"id": "m1"}]})
    fake.json("GET", r"https://www\.googleapis\.com/gmail/v1/users/me/messages/m1", {
        "snippet": snippet, "payload": {"headers": [{"name": "Subject", "value": subject}, {"name": "From", "value": "sales@acme.example"},
                                                    {"name": "Date", "value": "Mon, 3 Jun 2030 09:00:00 +0000"}]}})
def test_mail_is_offered_only_when_the_server_can_ask_for_it_and_never_read_before_the_person_opts_in(client, fresh, fake):
    s = start(client, fresh, "bob")
    assert s["mail"] == {"enabled": False, "connected": None, "can_connect": ["google", "microsoft"], "count": 0}
    gmail(fake)
    grant_mail("bob")
    s = client.get(f"/api/extensyvs/{fresh}/prep", headers=h("bob")).json()
    assert s["mail"]["connected"] == "google" and s["mail"]["enabled"] is False
    assert not fake.find("GET", "gmail")  # connected, but nothing is read until they say so for this Extensyv
    assert not any(x["kind"] == "mail" for x in s["sources"])
def test_opting_in_reads_previews_only_and_lists_each_message_as_a_source_that_can_be_removed(client, fresh, fake):
    start(client, fresh, "bob")
    gmail(fake)
    grant_mail("bob")
    r = client.patch(f"/api/extensyvs/{fresh}/prep", json={"mail": True}, headers=h("bob"))
    assert r.status_code == 200, r.text
    s = r.json()
    mail = next(x for x in s["sources"] if x["kind"] == "mail")
    assert mail["id"] == "mail:google:m1" and mail["title"] == "Acme renewal terms" and mail["included"]
    assert s["mail"] == {"enabled": True, "connected": "google", "can_connect": ["google", "microsoft"], "count": 1}
    listing, message = fake.find("GET", "/messages")[0], fake.find("GET", "/messages/m1")[0]
    assert "Acme" in str(listing.url) and listing.headers["authorization"].startswith("Bearer ")  # searches the first decision's title
    assert "format=metadata" in str(message.url) and "format=full" not in str(message.url)  # headers and a preview, never the body
    r = client.patch(f"/api/extensyvs/{fresh}/prep", json={"exclude": [mail["id"]]}, headers=h("bob")).json()
    assert next(x for x in r["sources"] if x["kind"] == "mail")["included"] is False
    r = client.patch(f"/api/extensyvs/{fresh}/prep", json={"mail": False}, headers=h("bob")).json()
    assert not any(x["kind"] == "mail" for x in r["sources"]) and r["mail"]["enabled"] is False and r["mail"]["count"] == 0
def test_mail_stays_in_the_persons_own_sealed_session(client, fresh, fake):
    start(client, fresh, "bob")
    gmail(fake, snippet="Our price is 240000 and the ZORBLAX clause stays")
    grant_mail("bob")
    client.patch(f"/api/extensyvs/{fresh}/prep", json={"mail": True}, headers=h("bob"))
    with session_scope() as s:
        row = s.exec(select(PrepSession).where(PrepSession.user_id == "bob")).one()
        assert "ZORBLAX" not in json.dumps(row.briefing_sealed) and "Acme renewal terms" not in json.dumps(row.briefing_sealed)
        assert not [e for e in s.exec(select(AuditEvent)).all() if "ZORBLAX" in json.dumps(e.payload)]
    assert client.get(f"/api/extensyvs/{fresh}/prep", headers=h("alice")).json()["status"] == "none"
    assert "ZORBLAX" not in json.dumps(client.get(f"/api/extensyvs/{fresh}/prep/overview", headers=h("alice")).json())
    assert not any(x["kind"] == "mail" for x in start(client, fresh, "carol")["sources"])  # nobody else's mail leaks into theirs
def test_the_assistant_reads_the_preview_when_it_plans(client, fresh, fake, monkeypatch):
    from app.prep import context
    from app.models import Extensyv
    start(client, fresh, "bob")
    gmail(fake, snippet="Acme will hold the price")
    grant_mail("bob")
    client.patch(f"/api/extensyvs/{fresh}/prep", json={"mail": True}, headers=h("bob"))
    from app.prep import service
    with session_scope() as s:
        p = service.require(s, fresh, "bob")
        brief = service._briefing(s, p)["briefing"]
    assert [m["excerpt"] for m in brief["mails"]] == ["Acme will hold the price"] and brief["mails"][0]["from"] == "sales@acme.example"
    _ = (context, Extensyv)
def test_mail_needs_a_grant_for_mail_not_just_a_calendar_connection(client, fresh, fake):
    start(client, fresh, "bob")
    gmail(fake)
    connect("google", owner_key="bob")  # calendar-only scopes
    r = client.patch(f"/api/extensyvs/{fresh}/prep", json={"mail": True}, headers=h("bob"))
    assert r.status_code == 409 and "Connect your mail" in r.json()["detail"] and not fake.find("GET", "gmail")
def test_a_mail_provider_error_is_said_out_loud_and_nothing_is_kept(client, fresh, fake):
    start(client, fresh, "bob")
    fake.json("GET", r"https://www\.googleapis\.com/gmail/v1/users/me/messages", {"error": "boom"}, status=500)
    grant_mail("bob")
    r = client.patch(f"/api/extensyvs/{fresh}/prep", json={"mail": True}, headers=h("bob"))
    assert r.status_code == 409 and "could not be read" in r.json()["detail"]
    assert client.get(f"/api/extensyvs/{fresh}/prep", headers=h("bob")).json()["mail"]["enabled"] is False
def test_microsoft_mail_uses_graph_search_and_the_body_preview(client, fresh, fake):
    start(client, fresh, "bob")
    fake.json("GET", r"https://graph\.microsoft\.com/v1\.0/me/messages", {"value": [{
        "id": "AAA", "subject": "Beta quote", "from": {"emailAddress": {"address": "beta@example.test"}},
        "receivedDateTime": "2030-06-03T09:00:00Z", "bodyPreview": "Our best quote is attached"}]})
    grant_mail("bob", "microsoft")
    r = client.patch(f"/api/extensyvs/{fresh}/prep", json={"mail": True}, headers=h("bob")).json()
    assert next(x for x in r["sources"] if x["kind"] == "mail")["title"] == "Beta quote" and r["mail"]["connected"] == "microsoft"
    req = fake.find("GET", "/me/messages")[0]
    assert "%24search" in str(req.url) or "$search" in str(req.url) and "bodyPreview" in str(req.url)
    assert req.headers["consistencylevel"] == "eventual"
def test_asking_for_mail_access_adds_only_the_read_only_scope_and_only_when_asked(client, people, fake):
    plain = client.post("/api/me/integrations/google", json={"return_to": "/account"}, headers=h("bob")).json()["authorize_url"]
    assert "gmail" not in plain
    asked = client.post("/api/me/integrations/google", json={"return_to": "/account", "mail": True}, headers=h("bob")).json()["authorize_url"]
    assert "gmail.readonly" in asked and "calendar" in asked  # the usual scopes plus mail
    ms = client.post("/api/me/integrations/microsoft", json={"mail": True}, headers=h("bob")).json()["authorize_url"]
    assert "Mail.Read" in ms
    with session_scope() as s:
        states = s.exec(select(IntegrationOAuthState).where(IntegrationOAuthState.user_id == "bob")).all()
        assert sorted(len(x.extra_scopes) for x in states) == [0, 1, 1]
    assert client.post("/api/me/integrations/google", json={"mail": True}, headers=h("bob")).status_code == 200
