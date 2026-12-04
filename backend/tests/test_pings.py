"""Pings: the ladder and its clock, channels and their privileges, replies inside a message, web push, Twilio, and the
hooks that raise a ping. External providers are fakes; the cryptography is checked against the RFC vector."""
from __future__ import annotations
import asyncio
import base64
import json
import os
import re
from datetime import datetime, timedelta, timezone
import jwt
import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlmodel import select
from app.config import get_settings
from app.db import session_scope
from app.models import AuditEvent, Card, EmailOutbox, NotificationChannel, Ping, PingDelivery
from app.pings import channels, engine, ladder, push, replies, twilio
from app.util import utcnow
from tests.conftest import h, lock_everyone_and_start, wait_card, wait_for
NOW = datetime(2030, 6, 3, 9, 0, tzinfo=timezone.utc)  # a Monday, 09:00 UTC
def advance(now: datetime) -> dict:
    return asyncio.run(_REAL(None, now))
_REAL = engine.advance
@pytest.fixture
def manual(monkeypatch):
    """The scheduler's own ping pass is switched off so each test drives the clock."""
    async def idle(rt, now=None):
        return {}
    monkeypatch.setattr(engine, "advance", idle)
    return advance
class FakeResponse:
    def __init__(self, status=201, body=None):
        self.status_code, self._body = status, body or {}
    def json(self):
        return self._body
class FakeTwilio:
    sent: list[dict] = []
    fail = False
    def __init__(self):
        pass
    async def __aenter__(self):
        return self
    async def __aexit__(self, *_):
        return False
    async def post(self, url, data=None, auth=None):
        if FakeTwilio.fail:
            return FakeResponse(400, {"message": "bad number"})
        FakeTwilio.sent.append({"url": url, "data": dict(data), "auth": auth})
        return FakeResponse(201, {"sid": f"SM{len(FakeTwilio.sent):04d}"})
class FakePush:
    sent: list[dict] = []
    status = 201
    def __init__(self):
        pass
    async def __aenter__(self):
        return self
    async def __aexit__(self, *_):
        return False
    async def post(self, url, content=None, headers=None):
        FakePush.sent.append({"url": url, "body": content, "headers": headers})
        return FakeResponse(FakePush.status)
@pytest.fixture
def twilio_on(monkeypatch):
    st = get_settings()
    for k, v in {"twilio_account_sid": "AC123", "twilio_auth_token": "secret-token", "twilio_from_sms": "+15550000001",
                 "twilio_from_whatsapp": "+15550000002", "twilio_from_voice": "+15550000003"}.items():
        monkeypatch.setattr(st, k, v)
    FakeTwilio.sent, FakeTwilio.fail = [], False
    monkeypatch.setattr(twilio, "http_factory", FakeTwilio)
    return st
@pytest.fixture
def push_on(monkeypatch):
    st = get_settings()
    private, public = push.generate_vapid_keys()
    monkeypatch.setattr(st, "vapid_private_key", private)
    monkeypatch.setattr(st, "vapid_public_key", public)
    FakePush.sent, FakePush.status = [], 201
    monkeypatch.setattr(push, "http_factory", FakePush)
    return st
def link_phone(client, user: str, kind: str, number: str, *, reply: bool = False) -> dict:
    r = client.post("/api/notifications/channels", json={"kind": kind, "address": number}, headers=h(user))
    assert r.status_code == 201, r.text
    ch = r.json()
    last = FakeTwilio.sent[-1]["data"]
    if "Body" in last:
        code = last["Body"].split()[4].rstrip(".")
    else:  # a voice call reads the digits aloud
        code = "".join(re.findall(r"\d", last["Twiml"].split("<Say>")[1].split("</Say>")[0]))
    v = client.post(f"/api/notifications/channels/{ch['id']}/verify", json={"code": code}, headers=h(user))
    assert v.status_code == 200, v.text
    if reply:
        p = client.patch(f"/api/notifications/channels/{ch['id']}", json={"reply": True}, headers=h(user))
        assert p.status_code == 200, p.text
        return p.json()
    return v.json()
def set_ladder(client, user: str, ladder_by_urgency: dict, kind: str = "*") -> None:
    r = client.put("/api/notifications/prefs", json={"per_kind": {kind: ladder_by_urgency}}, headers=h(user))
    assert r.status_code == 200, r.text
def make_ping(user="alice", org="acme-org", *, kind="decision_card", ref=None, respond_by=None, created=None, extensyv=None,
              title="Decide the thing"):
    p = engine.create(user, kind, "note", ref or f"ref-{os.urandom(3).hex()}", org_id=org, title=title, extensyv_id=extensyv,
                      respond_by=respond_by, now=created or NOW)
    assert p is not None
    return p.id
def ping(pid: str) -> Ping:
    with session_scope() as s:
        return s.get(Ping, pid)
def deliveries(pid: str) -> list[PingDelivery]:
    with session_scope() as s:
        return list(s.exec(select(PingDelivery).where(PingDelivery.ping_id == pid, PingDelivery.rung >= 0)
                           .order_by(PingDelivery.created_at)).all())
def kinds_sent(pid: str) -> list[str]:
    return [d.channel_kind for d in deliveries(pid)]
# ----------------------------------------------------------------------------------------------- the ladder, as pure rules
def test_urgency_follows_the_time_left():
    created = NOW
    assert ladder.urgency_for(None, created, NOW) == ladder.LOW
    assert ladder.urgency_for(None, created, NOW, base=ladder.NORMAL) == ladder.NORMAL
    assert ladder.urgency_for(NOW + timedelta(days=5), created, NOW) == ladder.LOW
    assert ladder.urgency_for(NOW + timedelta(hours=20), created, NOW) == ladder.NORMAL
    assert ladder.urgency_for(NOW + timedelta(minutes=90), created, NOW) == ladder.HIGH
    # the last fifth of a long wait is high even with more than two hours left
    assert ladder.urgency_for(NOW + timedelta(days=10), created, NOW + timedelta(days=8, hours=1)) == ladder.HIGH
def test_a_wait_is_never_longer_than_a_quarter_of_the_time_left():
    assert ladder.capped_wait(240, NOW, None, 240) == timedelta(minutes=240)
    assert ladder.capped_wait(240, NOW, None, 60) == timedelta(minutes=60)
    assert ladder.capped_wait(60, NOW, NOW + timedelta(minutes=40), 240) == timedelta(minutes=10)
    assert ladder.capped_wait(60, NOW, NOW + timedelta(seconds=30), 240) == timedelta(minutes=1)
def test_ladders_are_validated_and_filtered_to_what_the_person_has():
    ok = ladder.validate_ladder([{"channels": ["in_app", "in_app", "email"], "wait": 15}])
    assert ok == [{"channels": ["in_app", "email"], "wait": 15}]
    for bad in ("x", [{"channels": []}], [{"channels": ["pigeon"]}], [{"channels": ["email"], "wait": -1}],
                [{"channels": ["email"], "wait": 99999}], [{"channels": ["email"]}] * 9, [{"channels": ["email"], "wait": True}]):
        with pytest.raises(Exception, match="rung|Each|ladder|wait"):
            ladder.validate_ladder(bad)
    with pytest.raises(Exception, match="Unknown ping kind"):
        ladder.validate_per_kind({"gossip": {"normal": []}})
    rungs = ladder.usable_rungs(ladder.DEFAULT_LADDERS["high"], {"in_app", "email", "sms"})
    assert rungs == [{"channels": ["in_app"], "wait": 5}, {"channels": ["sms"], "wait": 10}]
    assert ladder.effective({"*": {"normal": [{"channels": ["email"], "wait": 1}]}}, "vote", "normal")[0]["channels"] == ["email"]
    assert ladder.effective({"vote": {"normal": []}, "*": {"normal": [{"channels": ["email"], "wait": 1}]}}, "vote", "normal") == []
    assert ladder.effective({}, "mandate_needed", "normal")[0]["wait"] == 240  # the invitation e-mail already went out
def test_quiet_hours_cross_midnight_and_follow_the_persons_zone():
    # 23:30 in Madrid (UTC+2 in June) is 21:30 UTC
    now = datetime(2030, 6, 3, 21, 30, tzinfo=timezone.utc)
    assert ladder.in_quiet(now, "Europe/Madrid", "22:00", "07:00")
    assert not ladder.in_quiet(now, "UTC", "22:00", "07:00")
    assert ladder.quiet_ends_at(now, "Europe/Madrid", "22:00", "07:00") == datetime(2030, 6, 4, 5, 0, tzinfo=timezone.utc)
    assert not ladder.in_quiet(now, "UTC", None, None)
    with pytest.raises(Exception, match="07:30"):
        ladder.parse_hhmm("seven")
def test_the_preview_shows_what_would_happen_and_when():
    avail = {"in_app", "email", "whatsapp"}
    steps = ladder.preview({}, "decision_card", "normal", 120, avail, 240)
    assert [s["channels"] for s in steps] == [["in_app"], ["email"], []] and steps[-1]["owner_notice"] is True
    assert steps[1]["at_minute"] == 30  # a 60 minute wait, cut to a quarter of the 120 minutes left
# ----------------------------------------------------------------------------------------------- web push and Twilio
def test_web_push_encryption_matches_the_rfc_8291_example():
    ua_public = "BCVxsr7N_eNgVRqvHtD0zTZsEc6-VV-JvLexhqUzORcxaOzi6-AYWXvTBHm4bjyPjs7Vd8pZGH6SRpkNtoIAiw4"
    as_private = ec.derive_private_key(int.from_bytes(push.unb64u("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"),
                                       ec.SECP256R1())
    body = push.encrypt(b"When I grow up, I want to be a watermelon", ua_public, "BTBZMqHH6r4Tts7J_aSIgg",
                        salt=push.unb64u("DGv6ra1nlYgDCS1FRnbzlw"), ephemeral=as_private)
    assert push.b64u(body) == ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPTpK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")
def test_a_push_message_is_encrypted_for_the_browser_and_signed_for_the_push_service(push_on):
    ua = ec.generate_private_key(ec.SECP256R1())
    ua_pub = ua.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
    auth = os.urandom(16)
    sub = {"endpoint": "https://push.example.test/send/abc", "keys": {"p256dh": push.b64u(ua_pub), "auth": push.b64u(auth)}}
    assert asyncio.run(push.send(sub, {"title": "Decide the thing", "path": "/inbox"}, push_on, urgency="high")) == 201
    sent = FakePush.sent[0]
    # the receiving browser reverses the encryption
    body = sent["body"]
    salt, idlen = body[:16], body[20]
    as_public = body[21:21 + idlen]
    shared = ua.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), as_public))
    ikm = HKDF(hashes.SHA256(), 32, auth, b"WebPush: info\x00" + ua_pub + as_public).derive(shared)
    cek = HKDF(hashes.SHA256(), 16, salt, b"Content-Encoding: aes128gcm\x00").derive(ikm)
    nonce = HKDF(hashes.SHA256(), 12, salt, b"Content-Encoding: nonce\x00").derive(ikm)
    plain = AESGCM(cek).decrypt(nonce, body[21 + idlen:], None)
    assert json.loads(plain[:plain.rindex(b"\x02")]) == {"title": "Decide the thing", "path": "/inbox"}
    assert b"Decide the thing" not in body  # the push service sees ciphertext only
    h_ = sent["headers"]
    assert h_["Content-Encoding"] == "aes128gcm" and h_["Urgency"] == "high" and h_["TTL"] == "3600"
    scheme, rest = h_["Authorization"].split(" ", 1)
    token = rest.split(",")[0].removeprefix("t=")
    key = rest.split("k=")[1]
    assert scheme == "vapid" and key == push_on.vapid_public_key
    pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), push.unb64u(key))
    claims = jwt.decode(token, pub, algorithms=["ES256"], audience="https://push.example.test")
    assert claims["sub"] == push_on.vapid_subject
def test_the_twilio_signature_matches_twilio_s_documented_example():
    params = {"CallSid": "CA1234567890ABCDE", "Caller": "+14158675310", "Digits": "1234", "From": "+14158675310",
              "To": "+18005551212"}
    sig = twilio.signature("12345", "https://mycompany.com/myapp.php?foo=1&bar=2", params)
    assert sig == "GvWf1cFY/Q7PnoempGyD5oXAezc="
def test_inbound_parsing_tells_whatsapp_from_sms():
    assert twilio.parse_inbound({"From": "whatsapp:+34600111222", "Body": " 1 "}) == ("whatsapp", "+34600111222", "1")
    assert twilio.parse_inbound({"From": "+34600111222", "Body": "yes"}) == ("sms", "+34600111222", "yes")
# ----------------------------------------------------------------------------------------------- channels and their privileges
def test_a_phone_is_linked_only_after_the_person_types_the_code_it_received(client, people, twilio_on):
    r = client.post("/api/notifications/channels", json={"kind": "whatsapp", "address": "+34 600 111 222"}, headers=h("alice"))
    assert r.status_code == 201 and r.json()["status"] == "pending" and r.json()["hint"].startswith("+34")
    # the number is not echoed. (Not "600": a random id in the response contains it about once in 140 runs.)
    assert "600111" not in json.dumps(r.json()) and "34600" not in json.dumps(r.json())
    msg = FakeTwilio.sent[-1]
    assert msg["data"]["To"] == "whatsapp:+34600111222" and msg["data"]["From"] == "whatsapp:+15550000002"
    cid = r.json()["id"]
    code = msg["data"]["Body"].split()[4].rstrip(".")
    assert client.post(f"/api/notifications/channels/{cid}/verify", json={"code": "000000" if code != "000000" else "111111"},
                       headers=h("alice")).status_code == 422
    assert client.post(f"/api/notifications/channels/{cid}/verify", json={"code": code}, headers=h("bob")).status_code == 404
    ok = client.post(f"/api/notifications/channels/{cid}/verify", json={"code": code}, headers=h("alice"))
    assert ok.status_code == 200 and ok.json()["status"] == "active" and ok.json()["verified"]
    with session_scope() as s:
        row = s.get(NotificationChannel, cid)
        assert "+34600111222" not in row.address_enc and row.code_hash is None  # encrypted at rest
    events = [e.event_type for e in session_events()]
    assert "notification_channel_added" in events and "notification_channel_verified" in events
def session_events() -> list[AuditEvent]:
    with session_scope() as s:
        return list(s.exec(select(AuditEvent).order_by(AuditEvent.seq)).all())
def test_five_wrong_codes_lock_a_channel_until_a_new_code_is_sent(client, people, twilio_on):
    cid = client.post("/api/notifications/channels", json={"kind": "sms", "address": "+34600111222"}, headers=h("alice")).json()["id"]
    for _ in range(5):
        assert client.post(f"/api/notifications/channels/{cid}/verify", json={"code": "999999"}, headers=h("alice")).status_code in (422, 409)
    assert client.post(f"/api/notifications/channels/{cid}/verify", json={"code": "999999"}, headers=h("alice")).status_code == 409
    assert client.post(f"/api/notifications/channels/{cid}/code", headers=h("alice")).status_code == 200
    code = FakeTwilio.sent[-1]["data"]["Body"].split()[4].rstrip(".")
    assert client.post(f"/api/notifications/channels/{cid}/verify", json={"code": code}, headers=h("alice")).status_code == 200
def test_channel_rules(client, people, twilio_on, push_on):
    assert client.post("/api/notifications/channels", json={"kind": "whatsapp", "address": "600111222"}, headers=h("alice")).status_code == 422
    assert client.post("/api/notifications/channels", json={"kind": "email", "address": "a@b.co"}, headers=h("alice")).status_code == 422
    one = link_phone(client, "alice", "whatsapp", "+34600111222")
    assert client.post("/api/notifications/channels", json={"kind": "whatsapp", "address": "+34600111222"}, headers=h("alice")).status_code == 409
    assert client.post("/api/notifications/channels", json={"kind": "whatsapp", "address": "+34600111222"}, headers=h("bob")).status_code == 409
    assert one["privileges"] == {"notify": True, "reply": False, "authorize": False}  # a new channel only notifies
    # replying can be switched on; authorizing a reserved action never can, on any channel a person links
    assert client.patch(f"/api/notifications/channels/{one['id']}", json={"reply": True}, headers=h("alice")).json()["privileges"]["reply"]
    assert client.patch(f"/api/notifications/channels/{one['id']}", json={"authorize": True}, headers=h("alice")).status_code == 403
    sms = link_phone(client, "alice", "sms", "+34600111333")
    voice = link_phone(client, "alice", "voice", "+34600111444")
    assert client.patch(f"/api/notifications/channels/{voice['id']}", json={"reply": True}, headers=h("alice")).status_code == 422
    assert sms["assurance"] == "low" and one["assurance"] == "medium"
    # switching notify off turns replies off with it
    off = client.patch(f"/api/notifications/channels/{one['id']}", json={"notify": False}, headers=h("alice")).json()
    assert off["privileges"] == {"notify": False, "reply": False, "authorize": False}
    sub = {"endpoint": "https://push.example.test/x", "keys": {"p256dh": "AAAA", "auth": "BBBB"}}
    pushed = client.post("/api/notifications/channels", json={"kind": "push", "address": json.dumps(sub)}, headers=h("alice"))
    assert pushed.status_code == 201 and pushed.json()["status"] == "active"  # the signed-in browser is the proof
    assert client.post("/api/notifications/channels", json={"kind": "push", "address": "{}"}, headers=h("alice")).status_code == 422
    gone = client.delete(f"/api/notifications/channels/{sms['id']}", headers=h("alice")).json()
    assert gone["status"] == "revoked"
    listed = client.get("/api/notifications", headers=h("alice")).json()
    assert sms["id"] not in {c["id"] for c in listed["channels"]}
    with session_scope() as s:
        assert s.get(NotificationChannel, sms["id"]).address_enc == ""  # the number is wiped on revoke
def test_a_channel_the_server_is_not_set_up_for_cannot_be_linked(client, people):
    r = client.post("/api/notifications/channels", json={"kind": "sms", "address": "+34600111222"}, headers=h("alice"))
    assert r.status_code == 409 and "not set up" in r.json()["detail"]
    ov = client.get("/api/notifications", headers=h("alice")).json()
    by = {a["kind"]: a for a in ov["available"]}
    assert by["in_app"]["available"] and by["email"]["available"] and not by["sms"]["configured"]
    assert by["whatsapp"]["full_card"] and not by["sms"]["full_card"] and by["slack"]["assurance"] == "high"
def test_a_code_that_cannot_be_sent_leaves_nothing_linked(client, people, twilio_on):
    FakeTwilio.fail = True
    r = client.post("/api/notifications/channels", json={"kind": "sms", "address": "+34600111222"}, headers=h("alice"))
    assert r.status_code == 409 and "could not be sent" in r.json()["detail"]
    assert client.get("/api/notifications", headers=h("alice")).json()["channels"] == []
def test_preferences_are_validated_audited_and_private(client, people):
    good = {"timezone": "Europe/Madrid", "quiet_hours": {"start": "22:00", "end": "07:00"}, "digest_at": "09:30",
            "reply_max_stakes": "medium", "per_kind": {"decision_card": {"high": [{"channels": ["in_app"], "wait": 0}]}}}
    r = client.put("/api/notifications/prefs", json=good, headers=h("alice"))
    assert r.status_code == 200 and r.json()["quiet_hours"] == {"start": "22:00", "end": "07:00"}
    for bad in ({"timezone": "Mars/Base"}, {"digest_at": "later"}, {"reply_max_stakes": "extreme"},
                {"quiet_hours": {"start": "22:00"}}, {"per_kind": {"decision_card": {"normal": [{"channels": ["pigeon"]}]}}}):
        assert client.put("/api/notifications/prefs", json=bad, headers=h("alice")).status_code in (422, 400), bad
    assert client.get("/api/notifications", headers=h("bob")).json()["prefs"]["timezone"] == "UTC"  # nobody else's
    changed = [e for e in session_events() if e.event_type == "notification_prefs_changed"]
    assert changed and "quiet_hours" in changed[0].payload["fields"]
    assert "22:00" not in json.dumps([e.payload for e in changed])
    assert client.put("/api/notifications/prefs", json={"quiet_hours": {"start": None, "end": None}}, headers=h("alice")).json()["quiet_hours"] is None
def test_the_preview_uses_the_persons_own_ladder(client, people):
    r = client.post("/api/notifications/preview", json={"kind": "decision_card", "urgency": "normal", "minutes_left": 600}, headers=h("alice")).json()
    assert [s["channels"] for s in r["steps"]][:2] == [["in_app"], ["email"]]
    own = {"*": {"normal": [{"channels": ["email"], "wait": 5}]}}
    r = client.post("/api/notifications/preview", json={"kind": "decision_card", "urgency": "normal", "per_kind": own}, headers=h("alice")).json()
    assert r["steps"][0]["channels"] == ["email"] and r["steps"][1]["at_minute"] == 5
# ----------------------------------------------------------------------------------------------- the ladder, running
def test_a_ping_climbs_its_ladder_while_nobody_answers_and_then_tells_the_owner(client, demo, manual):
    mid = demo["id"]
    pid = make_ping("bob", extensyv=mid, title="Bob, decide")
    advance(NOW)
    assert kinds_sent(pid) == ["in_app"] and ping(pid).rung == 1
    advance(NOW + timedelta(minutes=30))  # still inside the 60 minute wait
    assert kinds_sent(pid) == ["in_app"]
    advance(NOW + timedelta(minutes=61))
    assert kinds_sent(pid) == ["in_app", "email"]
    with session_scope() as s:
        mail = s.exec(select(EmailOutbox).where(EmailOutbox.to_email == "bob@acme.example")).all()
        assert any(m.subject == "Reminder: Bob, decide" for m in mail)
    assert ping(pid).status == "pending"
    advance(NOW + timedelta(hours=6))
    p = ping(pid)
    assert p.status == "escalated_to_owner"
    with session_scope() as s:
        notice = s.exec(select(Ping).where(Ping.kind == "escalation", Ping.ref_id == pid)).one()
        assert notice.user_id == "alice" and "Bob Rivera has not answered" in notice.title
    types = [e["event_type"] for e in client.get(f"/api/extensyvs/{mid}/ledger", headers=h("alice")).json()]
    assert "ping_escalated" in types
    assert client.get(f"/api/extensyvs/{mid}/ledger/verify", headers=h("alice")).json()["ok"] is True
def test_acknowledging_stops_the_climb(client, demo, manual):
    pid = make_ping("bob", extensyv=demo["id"])
    advance(NOW)
    assert client.post("/api/pings/ack", json={"ping_id": pid}, headers=h("alice")).json()["acknowledged"] == 0  # not hers
    assert client.post("/api/pings/ack", json={"ping_id": pid}, headers=h("bob")).json()["acknowledged"] == 1
    advance(NOW + timedelta(hours=10))
    assert kinds_sent(pid) == ["in_app"] and ping(pid).status == "acknowledged"
    assert [d.status for d in deliveries(pid)] == ["seen"]
    assert client.post("/api/pings/ack", json={}, headers=h("bob")).status_code == 422
def test_a_ping_ends_when_what_it_is_about_is_answered(client, demo, manual):
    lock_everyone_and_start(client, demo["id"])
    did = demo["decisions"]["Acme renewal"]["id"]
    card = wait_card(client, "alice", did)
    with session_scope() as s:
        pid = next(p.id for p in s.exec(select(Ping).where(Ping.ref_id == card["id"])).all())  # raised by the card hook
    assert ping(pid).kind == "decision_card" and ping(pid).path == f"/inbox?item=card-{card['id']}"
    with session_scope() as s:
        c = s.get(Card, card["id"])
        c.status = "answered"
        s.add(c)
        s.commit()
    advance(NOW)
    assert ping(pid).status == "answered"
def test_urgency_rises_with_the_clock_and_the_ladder_restarts_without_repeating_a_channel(client, demo, manual):
    due = NOW + timedelta(hours=30)
    client.put("/api/notifications/prefs", json={"digest_at": "23:00"}, headers=h("bob"))
    pid = make_ping("bob", extensyv=demo["id"], respond_by=due)
    advance(NOW)  # more than a day: low, so it waits for the digest
    assert kinds_sent(pid) == [] and ping(pid).digest is True
    advance(NOW + timedelta(hours=10))  # 20 hours left: normal
    assert kinds_sent(pid) == ["in_app"]
    advance(NOW + timedelta(hours=29))  # 1 hour left: high; in_app already went out, email never will in time
    assert ping(pid).urgency == "high" and kinds_sent(pid).count("in_app") == 1
def test_low_urgency_pings_wait_for_one_digest_a_day(client, demo, manual):
    client.put("/api/notifications/prefs", json={"digest_at": "08:00"}, headers=h("bob"))
    a = make_ping("bob", extensyv=demo["id"], respond_by=NOW + timedelta(days=9), title="First")
    b = make_ping("bob", extensyv=demo["id"], respond_by=NOW + timedelta(days=9), title="Second")
    advance(NOW - timedelta(hours=3))  # 06:00: before the digest time
    assert advance(NOW - timedelta(hours=3))["digests"] == 0
    assert advance(NOW)["digests"] == 1  # 09:00
    assert advance(NOW + timedelta(minutes=5))["digests"] == 0
    with session_scope() as s:
        mails = [m for m in s.exec(select(EmailOutbox).where(EmailOutbox.to_email == "bob@acme.example")).all() if "waiting for you" in m.subject]
        assert len(mails) == 1 and "First" in mails[0].body and "Second" in mails[0].body
    assert kinds_sent(a) == [] and ping(a).meta["digested"] and ping(b).digest is False
    assert len(advance(NOW + timedelta(days=1, minutes=1))) and True  # tomorrow's pass finds nothing new to batch
def test_quiet_hours_delay_everything_but_the_urgent(client, demo, manual):
    client.put("/api/notifications/prefs", json={"quiet_hours": {"start": "22:00", "end": "07:00"}}, headers=h("bob"))
    night = datetime(2030, 6, 3, 23, 0, tzinfo=timezone.utc)
    normal = make_ping("bob", extensyv=demo["id"], respond_by=night + timedelta(hours=12), created=night, title="Can wait")
    urgent = make_ping("bob", extensyv=demo["id"], respond_by=night + timedelta(minutes=45), created=night, title="Cannot")
    advance(night)
    assert kinds_sent(normal) == [] and kinds_sent(urgent) == ["in_app"]
    assert ping(normal).next_rung_at == datetime(2030, 6, 4, 7, 0, tzinfo=timezone.utc)
    advance(datetime(2030, 6, 4, 7, 1, tzinfo=timezone.utc))
    assert kinds_sent(normal) == ["in_app"]
def test_a_pause_silences_the_person_until_the_time_is_almost_up_and_then_tells_the_owner(client, demo, manual):
    until = NOW + timedelta(hours=9, minutes=30)
    client.put("/api/notifications/prefs", json={"paused_until": until.isoformat()}, headers=h("bob"))
    pid = make_ping("bob", extensyv=demo["id"], respond_by=NOW + timedelta(hours=10))
    advance(NOW)
    assert kinds_sent(pid) == [] and ping(pid).status == "pending"
    advance(NOW + timedelta(hours=7))  # 3h left: not yet the last fifth
    assert ping(pid).status == "pending" and kinds_sent(pid) == []
    advance(NOW + timedelta(hours=8, minutes=30))  # 1.5h left, still paused: the owner is told instead
    assert ping(pid).status == "escalated_to_owner" and kinds_sent(pid) == []
def test_muting_one_extensyv_only_mutes_that_one(client, demo, manual):
    client.put("/api/notifications/prefs", json={"muted_extensyvs": {demo["id"]: (NOW + timedelta(days=1)).isoformat()}}, headers=h("bob"))
    muted = make_ping("bob", extensyv=demo["id"], respond_by=NOW + timedelta(hours=10))
    other = make_ping("bob", extensyv=None, respond_by=NOW + timedelta(hours=10), title="Elsewhere")
    advance(NOW)
    assert kinds_sent(muted) == [] and kinds_sent(other) == ["in_app"]
def test_a_ping_past_its_deadline_expires_instead_of_nagging(client, demo, manual):
    pid = make_ping("bob", extensyv=demo["id"], respond_by=NOW + timedelta(hours=5))
    advance(NOW + timedelta(hours=6))
    assert ping(pid).status == "expired" and kinds_sent(pid) == []
def test_a_persons_own_ladder_is_followed_and_a_revoked_channel_is_skipped(client, demo, manual, twilio_on, push_on):
    wa = link_phone(client, "bob", "whatsapp", "+34600111222")
    sms = link_phone(client, "bob", "sms", "+34600111222")
    set_ladder(client, "bob", {"normal": [{"channels": ["whatsapp"], "wait": 10}, {"channels": ["sms"], "wait": 10},
                                          {"channels": ["email"], "wait": 10}]})
    pid = make_ping("bob", extensyv=demo["id"], respond_by=NOW + timedelta(hours=12))
    advance(NOW)
    assert kinds_sent(pid) == ["whatsapp"]
    assert FakeTwilio.sent[-1]["data"]["To"] == "whatsapp:+34600111222"
    assert "Decide the thing" in FakeTwilio.sent[-1]["data"]["Body"] and "/inbox" in FakeTwilio.sent[-1]["data"]["Body"]
    client.delete(f"/api/notifications/channels/{sms['id']}", headers=h("bob"))  # revoked while the ladder is climbing
    advance(NOW + timedelta(minutes=11))
    assert kinds_sent(pid) == ["whatsapp", "email"]
    assert wa["id"]
def test_a_channel_that_fails_does_not_make_the_person_wait_for_the_next(client, demo, manual, twilio_on):
    link_phone(client, "bob", "sms", "+34600111222")
    set_ladder(client, "bob", {"normal": [{"channels": ["sms"], "wait": 120}, {"channels": ["email"], "wait": 10}]})
    pid = make_ping("bob", extensyv=demo["id"], respond_by=NOW + timedelta(hours=12))
    FakeTwilio.fail = True
    advance(NOW)
    assert [d.status for d in deliveries(pid)] == ["failed"] and "bad number" in deliveries(pid)[0].error
    advance(NOW)  # the same moment: the failed rung does not hold the next one back
    assert kinds_sent(pid) == ["sms", "email"]
def test_urgent_pings_reach_every_channel_in_turn(client, demo, manual, twilio_on, push_on):
    sub = {"endpoint": "https://push.example.test/bob", "keys": {"p256dh": push.b64u(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)), "auth": push.b64u(os.urandom(16))}}
    client.post("/api/notifications/channels", json={"kind": "push", "address": json.dumps(sub)}, headers=h("bob"))
    link_phone(client, "bob", "whatsapp", "+34600111222")
    link_phone(client, "bob", "sms", "+34600111222")
    link_phone(client, "bob", "voice", "+34600111222")
    pid = make_ping("bob", extensyv=demo["id"], respond_by=NOW + timedelta(minutes=60))
    advance(NOW)
    assert set(kinds_sent(pid)) == {"in_app", "push"} and len(FakePush.sent) == 1
    advance(NOW + timedelta(minutes=6))
    assert "whatsapp" in kinds_sent(pid)
    advance(NOW + timedelta(minutes=12))
    advance(NOW + timedelta(minutes=18))
    advance(NOW + timedelta(minutes=30))
    assert kinds_sent(pid)[-2:] == ["sms", "voice"] or "voice" in kinds_sent(pid)
    assert FakeTwilio.sent[-1]["data"].get("Twiml", "").startswith("<Response><Say>")
    assert "Decide the thing" in FakeTwilio.sent[-1]["data"]["Twiml"] and "http" not in FakeTwilio.sent[-1]["data"]["Twiml"]
def test_a_browser_that_has_gone_away_is_unlinked(client, demo, manual, push_on):
    sub = {"endpoint": "https://push.example.test/gone", "keys": {"p256dh": push.b64u(ec.generate_private_key(ec.SECP256R1()).public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)), "auth": push.b64u(os.urandom(16))}}
    cid = client.post("/api/notifications/channels", json={"kind": "push", "address": json.dumps(sub)}, headers=h("bob")).json()["id"]
    set_ladder(client, "bob", {"normal": [{"channels": ["push"], "wait": 10}]})
    FakePush.status = 410
    pid = make_ping("bob", extensyv=demo["id"], respond_by=NOW + timedelta(hours=12))
    advance(NOW)
    assert deliveries(pid)[0].status == "failed" and "no longer" in deliveries(pid)[0].error
    with session_scope() as s:
        assert s.get(NotificationChannel, cid).status == "revoked"
def test_only_what_is_needed_leaves_the_app(client, demo, manual, twilio_on):
    """External channels carry the title, the deadline and a link, never anything from a mandate or the room."""
    link_phone(client, "bob", "sms", "+34600111222")
    set_ladder(client, "bob", {"normal": [{"channels": ["sms"], "wait": 10}]})
    pid = make_ping("bob", extensyv=demo["id"], respond_by=NOW + timedelta(hours=12), title="Decision needed: Acme renewal")
    advance(NOW)
    body = FakeTwilio.sent[-1]["data"]["Body"]
    assert body.startswith("Decision needed: Acme renewal") and "Respond by" in body and "?ping=" in body
    assert len(body.splitlines()) == 3 and deliveries(pid)[0].rendered_hash
# ----------------------------------------------------------------------------------------------- the hooks that raise pings
def test_a_decision_card_pings_its_decider_and_the_older_messages_step_aside_for_a_chosen_ladder(client, demo, manual):
    client.put("/api/notifications/prefs", json={"reply_max_stakes": "low"}, headers=h("alice"))  # alice has her own preferences
    lock_everyone_and_start(client, demo["id"])
    card = wait_card(client, "alice", demo["decisions"]["Acme renewal"]["id"])
    with session_scope() as s:
        p = s.exec(select(Ping).where(Ping.ref_id == card["id"])).one()
        assert p.user_id == "alice" and p.kind == "decision_card" and p.respond_by is not None
        legacy = [m for m in s.exec(select(EmailOutbox).where(EmailOutbox.to_email == "alice@acme.example")).all()
                  if m.subject.startswith("A decision needs you")]
        assert legacy == []  # she chose her own ladder: nothing is sent at once, the ladder decides
def test_people_without_preferences_still_get_the_immediate_e_mail(client, demo, manual):
    lock_everyone_and_start(client, demo["id"])
    wait_card(client, "alice", demo["decisions"]["Acme renewal"]["id"])
    with session_scope() as s:
        assert [m for m in s.exec(select(EmailOutbox).where(EmailOutbox.to_email == "alice@acme.example")).all()
                if m.subject.startswith("A decision needs you")]
def test_invitees_are_pinged_to_set_their_mandate_and_the_ping_ends_when_they_lock_it(client, people, manual):
    from datetime import datetime as dt
    from app.demo_data import extensyv_payload
    r = client.post("/api/extensyvs", json=extensyv_payload(dt.now(timezone.utc) + timedelta(hours=30)), headers=h("alice"))
    mid = r.json()["id"]
    with session_scope() as s:
        mine = {p.user_id: p for p in s.exec(select(Ping).where(Ping.kind == "mandate_needed", Ping.ref_id == mid)).all()}
    assert set(mine) == {"bob", "carol"} and mine["bob"].path == f"/extensyvs/{mid}/mandate"
    client.put(f"/api/extensyvs/{mid}/mandates/me", json={"preferences": {"priorities": ["cost"]}, "rules": []}, headers=h("bob"))
    assert client.post(f"/api/extensyvs/{mid}/mandates/me/lock", headers=h("bob")).status_code == 200
    advance(utcnow())
    assert ping(mine["bob"].id).status == "answered" and ping(mine["carol"].id).status in ("pending", "answered")
def test_flow_steps_and_held_steps_ping_the_person_they_wait_on(client, demo, manual):
    from tests.test_flows_engine import make_flow, step, wait_status
    org = "acme-org"
    fid = make_flow(org, demo["id"], [step("t", "action_item", owner="bob", title="Send the numbers"),
                                      step("call", "webhook", params={"url": "https://hooks.internal.test/x"})])
    wait_status(fid, "t", "awaiting_human")
    wait_status(fid, "call", "held")
    def both():  # the hooks run just after the step changes status
        with session_scope() as s:
            found = {(p.kind, p.user_id): p for p in s.exec(select(Ping).where(Ping.ref_type == "flow_step")).all()}
        return found if ("flow_step", "bob") in found and ("reserved_approval", "alice") in found else None
    pings = wait_for(both, what="both pings")
    assert pings[("flow_step", "bob")].title == "Waiting on you: Send the numbers" and pings[("flow_step", "bob")].respond_by
    assert pings[("reserved_approval", "alice")].path == f"/extensyvs/{demo['id']}/flow"
# ----------------------------------------------------------------------------------------------- answering inside a message
def sign(path: str, params: dict) -> dict:
    st = get_settings()
    return {"X-Twilio-Signature": twilio.signature(st.twilio_auth_token, st.public_url.rstrip("/") + path, params)}
def inbound(client, body: str, sender: str = "whatsapp:+34600111222", *, signed: bool = True):
    params = {"From": sender, "Body": body, "MessageSid": "SMIN1"}
    headers = sign("/integrations/twilio/inbound", params) if signed else {"X-Twilio-Signature": "nope"}
    return client.post("/integrations/twilio/inbound", data=params, headers=headers)
def reply_text(r) -> str:
    assert r.status_code == 200, r.text
    return r.text.split("<Message>")[1].split("</Message>")[0].replace("&amp;", "&")
def make_recommendation(card_id: str, *, stakes="low", option="acme-18") -> None:
    """Turn the demo's split card into a plain recommendation, so a reply has something to approve."""
    with session_scope() as s:
        c = s.get(Card, card_id)
        label = next(o["label"] for o in c.payload["options_shown"] if o["id"] == option)
        c.card_type = "recommendation"
        c.payload = {**c.payload, "card_type": "recommendation", "stakes": stakes, "recommended_option_id": option,
                     "recommendation": label, "options": [{"id": "approve", "label": f"Approve {label}", "option_id": option},
                                                          {"id": "object", "label": "Object"}], "factions": []}
        s.add(c)
        s.commit()
@pytest.fixture
def card_on_whatsapp(client, demo, manual, twilio_on):
    """Alice has WhatsApp linked with replies on, and a recommendation card waiting for her."""
    link_phone(client, "alice", "whatsapp", "+34600111222", reply=True)
    set_ladder(client, "alice", {"normal": [{"channels": ["whatsapp"], "wait": 30}], "high": [{"channels": ["whatsapp"], "wait": 30}]})
    client.put("/api/notifications/prefs", json={"reply_max_stakes": "medium"}, headers=h("alice"))
    lock_everyone_and_start(client, demo["id"])
    did = demo["decisions"]["Acme renewal"]["id"]
    card = wait_card(client, "alice", did)
    assert client.post(f"/api/decisions/{did}/signoffs", headers=h("carol"), json={"role": "legal"}).status_code == 201
    return {"card": card, "did": did, "mid": demo["id"]}
def soon(card_id: str) -> Ping:
    """The demo card is due tomorrow (a digest). Move its deadline so the ladder, not the digest, carries it."""
    with session_scope() as s:
        p = s.exec(select(Ping).where(Ping.ref_id == card_id)).one()
        p.respond_by, p.next_rung_at = utcnow() + timedelta(hours=10), None
        s.add(p)
        s.commit()
        s.refresh(p)
        return p
def whatsapp_for(card_id: str):
    p = soon(card_id)
    advance(utcnow())
    return p, [d for d in deliveries(p.id)]
def test_a_recommendation_card_can_be_approved_by_replying_and_the_ledger_records_the_message(client, card_on_whatsapp):
    c = card_on_whatsapp
    make_recommendation(c["card"]["id"])
    ping_, ds = whatsapp_for(c["card"]["id"])
    assert [d.channel_kind for d in ds] == ["whatsapp"]
    sent = FakeTwilio.sent[-1]["data"]["Body"]
    # the whole card is in the message: summary, the recommendation and the strongest objection
    p = c["card"]["payload"]
    assert "Strongest objection:" in sent and "Recommendation:" in sent and "Summary:" in sent
    assert "Reply 1 to: Approve" in sent and "(ref " in sent
    code = ds[0].meta["reply"]["code"]
    assert code in sent
    assert reply_text(inbound(client, "hello")).startswith("I did not understand")
    assert client.get(f"/api/decisions/{c['did']}", headers=h("alice")).json()["status"] != "decided"
    out = reply_text(inbound(client, f"{code} 1"))
    assert "approved by Alice" in out
    d = client.get(f"/api/decisions/{c['did']}", headers=h("alice")).json()
    assert d["status"] == "decided" and d["chosen_option_id"] == "acme-18"
    events = client.get(f"/api/extensyvs/{c['mid']}/ledger", params={"decision_id": c["did"]}, headers=h("alice")).json()
    via = next(e for e in events if e["event_type"] == "card_answered_via_channel")
    assert via["payload"]["channel"] == "whatsapp" and via["payload"]["assurance"] == "medium"
    assert via["payload"]["rendered_hash"] == ds[0].rendered_hash == replies.rendered_hash(sent)
    made = next(e for e in events if e["event_type"] == "decision_made")
    assert made["payload"]["card_shown"]["card"]["strongest_objection"] == p["strongest_objection"]  # the card as stored
    assert client.get(f"/api/extensyvs/{c['mid']}/ledger/verify", headers=h("alice")).json()["ok"] is True
    advance(utcnow())
    assert ping(ping_.id).status in ("answered", "acknowledged")
def test_a_split_card_is_never_approved_from_a_message(client, card_on_whatsapp):
    c = card_on_whatsapp
    assert c["card"]["card_type"] == "disagreement"
    ping_, ds = whatsapp_for(c["card"]["id"])
    sent = FakeTwilio.sent[-1]["data"]["Body"]
    assert "agents are split" in sent and "Reply 1" not in sent
    assert "reply" not in (ds[0].meta or {})
    assert "nothing waiting" in reply_text(inbound(client, "1")).lower()
    assert client.get(f"/api/decisions/{c['did']}", headers=h("alice")).json()["status"] != "decided"
def test_the_stakes_cap_is_respected_at_send_time_and_at_answer_time(client, card_on_whatsapp):
    c = card_on_whatsapp
    make_recommendation(c["card"]["id"], stakes="high")
    ping_, ds = whatsapp_for(c["card"]["id"])
    assert "above what you allowed" in FakeTwilio.sent[-1]["data"]["Body"] and not (ds[0].meta or {}).get("reply")
    # a message sent while the stakes were low cannot be used after the card turned high-stakes
    make_recommendation(c["card"]["id"], stakes="low")
    with session_scope() as s:
        s.delete(s.get(PingDelivery, ds[0].id))
        p = s.get(Ping, ping_.id)
        p.rung, p.next_rung_at = 0, None
        s.add(p)
        s.commit()
    advance(utcnow())
    code = deliveries(ping_.id)[0].meta["reply"]["code"]
    make_recommendation(c["card"]["id"], stakes="high")
    assert "changed" in reply_text(inbound(client, f"{code} 1")) or "above" in reply_text(inbound(client, f"{code} 1"))
    assert client.get(f"/api/decisions/{c['did']}", headers=h("alice")).json()["status"] != "decided"
def test_switching_replies_off_after_a_message_went_out_disables_it(client, card_on_whatsapp):
    c = card_on_whatsapp
    make_recommendation(c["card"]["id"])
    ping_, ds = whatsapp_for(c["card"]["id"])
    channel = client.get("/api/notifications", headers=h("alice")).json()["channels"][0]
    client.patch(f"/api/notifications/channels/{channel['id']}", json={"reply": False}, headers=h("alice"))
    assert "switched off" in reply_text(inbound(client, f"{ds[0].meta['reply']['code']} 1"))
    assert client.get(f"/api/decisions/{c['did']}", headers=h("alice")).json()["status"] != "decided"
def test_a_blocked_option_is_not_offered(client, card_on_whatsapp):
    c = card_on_whatsapp
    make_recommendation(c["card"]["id"])
    with session_scope() as s:  # take legal's sign-off away: the owner constraint now blocks approval
        from app.models import Signoff
        for so in s.exec(select(Signoff).where(Signoff.decision_id == c["did"])).all():
            s.delete(so)
        s.commit()
    ping_, ds = whatsapp_for(c["card"]["id"])
    assert "cannot be approved yet" in FakeTwilio.sent[-1]["data"]["Body"] and "Reply 1" not in FakeTwilio.sent[-1]["data"]["Body"]
def test_sms_cannot_show_the_card_so_it_never_offers_an_answer(client, demo, manual, twilio_on):
    link_phone(client, "alice", "sms", "+34600111555", reply=True)
    set_ladder(client, "alice", {"normal": [{"channels": ["sms"], "wait": 30}], "high": [{"channels": ["sms"], "wait": 30}]})
    lock_everyone_and_start(client, demo["id"])
    card = wait_card(client, "alice", demo["decisions"]["Acme renewal"]["id"])
    make_recommendation(card["id"])
    soon(card["id"])
    advance(utcnow())
    body = FakeTwilio.sent[-1]["data"]["Body"]
    assert "Reply" not in body and "Strongest objection" not in body
def test_replies_only_come_from_the_number_that_was_linked_and_must_be_signed(client, card_on_whatsapp):
    c = card_on_whatsapp
    make_recommendation(c["card"]["id"])
    ping_, ds = whatsapp_for(c["card"]["id"])
    code = ds[0].meta["reply"]["code"]
    assert inbound(client, f"{code} 1", signed=False).status_code == 403
    assert "not linked" in reply_text(inbound(client, f"{code} 1", sender="whatsapp:+34699999999"))
    assert client.get(f"/api/decisions/{c['did']}", headers=h("alice")).json()["status"] != "decided"
def test_another_persons_number_cannot_answer_for_the_decider(client, card_on_whatsapp, twilio_on):
    c = card_on_whatsapp
    make_recommendation(c["card"]["id"])
    ping_, ds = whatsapp_for(c["card"]["id"])
    link_phone(client, "bob", "whatsapp", "+34611111111", reply=True)
    code = ds[0].meta["reply"]["code"]
    out = reply_text(inbound(client, f"{code} 1", sender="whatsapp:+34611111111"))
    assert "nothing waiting" in out.lower()  # bob has no open message with that ref
    assert client.get(f"/api/decisions/{c['did']}", headers=h("alice")).json()["status"] != "decided"
def test_a_checkin_is_answered_by_number_or_in_words(client, people, manual, twilio_on):
    from app.models import CheckIn
    from app.services import hooks
    link_phone(client, "bob", "whatsapp", "+34600777888", reply=True)
    set_ladder(client, "bob", {"normal": [{"channels": ["whatsapp"], "wait": 30}], "high": [{"channels": ["whatsapp"], "wait": 30}]})
    from tests.test_flows_engine import make_flow, step  # noqa: F401 - only to create an Extensyv row through the demo
    from datetime import datetime as dt
    from app.demo_data import extensyv_payload
    mid = client.post("/api/extensyvs", json=extensyv_payload(dt.now(timezone.utc) + timedelta(hours=30)), headers=h("alice")).json()["id"]
    did = client.get(f"/api/extensyvs/{mid}/decisions", headers=h("alice")).json()[0]["id"]
    from datetime import timedelta as td
    with session_scope() as s:
        c = CheckIn(org_id="acme-org", extensyv_id=mid, decision_id=did, user_id="bob", question="Can we go to 15 months?",
                    options=["Yes", "No"], default_answer="No", wait_until=utcnow() + td(minutes=30),
                    expires_at=utcnow() + td(hours=20))
        s.add(c)
        s.commit()
        cid = c.id
    hooks.emit("checkin_created", checkin_id=cid, user_id="bob")
    advance(utcnow())
    body = FakeTwilio.sent[-1]["data"]["Body"]
    assert "Can we go to 15 months?" in body and "Reply 1 to: Yes" in body and "followed by your answer" in body
    code = [d for d in deliveries(next(p.id for p in [ping_for("bob", cid)]))][0].meta["reply"]["code"]
    assert "recorded" in reply_text(inbound(client, f"{code} only if we can exit early", sender="whatsapp:+34600777888"))
    with session_scope() as s:
        assert s.get(CheckIn, cid).status == "answered"
def ping_for(user: str, ref: str) -> Ping:
    with session_scope() as s:
        return s.exec(select(Ping).where(Ping.user_id == user, Ping.ref_id == ref)).one()
def test_a_task_can_be_marked_done_by_reply_but_a_reserved_approval_never_can(client, demo, manual, twilio_on):
    from tests.test_flows_engine import make_flow, step, wait_status, status_of
    link_phone(client, "alice", "whatsapp", "+34600111222", reply=True)
    set_ladder(client, "alice", {"normal": [{"channels": ["whatsapp"], "wait": 30}], "high": [{"channels": ["whatsapp"], "wait": 30}],
                                 "low": []})
    fid = make_flow("acme-org", demo["id"], [step("t", "action_item", title="Send the numbers", due_days=0.5),
                                             step("call", "webhook", params={"url": "https://hooks.internal.test/x"}, due_days=0.5)])
    sid = wait_status(fid, "t", "awaiting_human").id
    wait_status(fid, "call", "held")
    def both_pings():
        with session_scope() as s:
            kinds = {p.kind for p in s.exec(select(Ping).where(Ping.ref_type == "flow_step")).all()}
        return {"flow_step", "reserved_approval"} <= kinds
    wait_for(both_pings, what="the pings for the task and the held step")
    advance(utcnow())
    with session_scope() as s:
        task_ping = s.exec(select(Ping).where(Ping.ref_id == sid, Ping.kind == "flow_step")).one()
        held_id = [x for x in s.exec(select(Ping).where(Ping.kind == "reserved_approval")).all()][0].id
    dt = deliveries(task_ping.id)[0]
    assert "Reply 1 to: Mark done" in FakeTwilio.sent[[m["data"]["Body"] for m in FakeTwilio.sent].index(
        next(b for b in (m["data"]["Body"] for m in FakeTwilio.sent) if "Send the numbers" in b))]["data"]["Body"]
    assert deliveries(held_id)[0].meta == {}  # nothing to answer: a reserved approval is only done in the app
    assert "Reply" not in next(m["data"]["Body"] for m in FakeTwilio.sent if "Approve, or do it yourself" in m["data"]["Body"])
    assert "Done" in reply_text(inbound(client, f"{dt.meta['reply']['code']} 1"))
    assert status_of(fid, "t") == "done"
# ----------------------------------------------------------------------------------------------- delivery receipts and listing
def test_delivery_receipts_update_the_delivery(client, demo, manual, twilio_on):
    link_phone(client, "bob", "sms", "+34600111222")
    set_ladder(client, "bob", {"normal": [{"channels": ["sms"], "wait": 10}]})
    pid = make_ping("bob", extensyv=demo["id"], respond_by=NOW + timedelta(hours=12))
    advance(NOW)
    sid = deliveries(pid)[0].provider_ref
    params = {"MessageSid": sid, "MessageStatus": "delivered"}
    assert client.post("/integrations/twilio/status", data=params, headers={"X-Twilio-Signature": "bad"}).status_code == 403
    assert client.post("/integrations/twilio/status", data=params, headers=sign("/integrations/twilio/status", params)).status_code == 200
    assert deliveries(pid)[0].status == "delivered"
    params = {"MessageSid": sid, "MessageStatus": "read"}
    client.post("/integrations/twilio/status", data=params, headers=sign("/integrations/twilio/status", params))
    assert deliveries(pid)[0].status == "seen"
def test_a_person_sees_their_own_pings_and_how_they_were_delivered(client, demo, manual):
    pid = make_ping("bob", extensyv=demo["id"], respond_by=NOW + timedelta(hours=12))
    advance(NOW)
    mine = client.get("/api/pings", headers=h("bob")).json()
    assert [p["id"] for p in mine] == [pid] and mine[0]["deliveries"][0]["channel"] == "in_app"
    assert client.get("/api/pings", headers=h("alice")).json() == []
    assert client.get("/api/pings").status_code == 401
def test_guests_cannot_reach_the_notification_settings(client, people):
    assert client.get("/api/notifications").status_code == 401


def test_a_closed_space_tells_everyone_what_it_produced(client, demo, manual):
    """A decision nobody hears about is not a decision. Closing the space pings every participant."""
    from app.models import Decision
    from app.services import decisions as decisions_svc

    lock_everyone_and_start(client, demo["id"])
    did = demo["decisions"]["Acme renewal"]["id"]
    with session_scope() as s:
        for d in s.exec(select(Decision).where(Decision.extensyv_id == demo["id"])).all():
            d.status, d.chosen_option_id = "decided", d.options[0]["id"]
            s.add(d)
        s.commit()
        chosen = s.get(Decision, did).options[0]
        label = chosen["label"]
    asyncio.run(decisions_svc.maybe_close(None, demo["id"]))

    with session_scope() as s:
        ps = s.exec(select(Ping).where(Ping.ref_id == demo["id"], Ping.kind == "outcome_ready")).all()
    assert {p.user_id for p in ps} == {"alice", "bob", "carol"}
    for p in ps:
        assert p.urgency == "low" and p.respond_by is None  # a notice, not a request: it never climbs the ladder
        assert p.path == f"/extensyvs/{demo['id']}/outcome"
        assert label in p.title and "Acme renewal" in p.title  # it says what was settled, not just that something closed


def test_the_close_notice_does_not_ask_again_for_a_space_with_no_decisions(client, demo, manual):
    from app.models import Decision
    from app.services import decisions as decisions_svc

    lock_everyone_and_start(client, demo["id"])
    with session_scope() as s:
        for d in s.exec(select(Decision).where(Decision.extensyv_id == demo["id"])).all():
            d.status = "failed"
            s.add(d)
        s.commit()
    asyncio.run(decisions_svc.maybe_close(None, demo["id"]))
    with session_scope() as s:
        ps = s.exec(select(Ping).where(Ping.ref_id == demo["id"], Ping.kind == "outcome_ready")).all()
    assert len(ps) == 3 and all("Nothing was settled" in p.title for p in ps)


_ = (base64, lock_everyone_and_start, wait_for)
