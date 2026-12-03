"""How a person is reached: their channels, their ladder, quiet hours and pauses, and the pings waiting for them. Also the
two public endpoints Twilio calls (an inbound WhatsApp or SMS reply, and a delivery receipt), both checked by signature."""
from __future__ import annotations
import logging
from typing import Any, Literal
from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field
from sqlmodel import Session, select
from .. import tenancy
from ..config import get_settings
from ..db import get_session, session_scope
from ..models import NotificationChannel, Ping, PingDelivery
from ..pings import channels as ch
from ..pings import delivery, engine, ladder, replies, twilio
from ..pings import prefs as prefs_svc
from ..runtime import Runtime
from ..services import app_settings
from ..services.errors import Conflict, Forbidden, Invalid, NotFound
from ..util import utcnow
from .deps import Auth, auth_context, ip_of, runtime
log = logging.getLogger("extensyv.pings")
router = APIRouter(tags=["notifications"])
def _available(s: Session, auth: Auth) -> list[dict[str, Any]]:
    on = ch.available_kinds(s, auth.org.id, auth.user.id)
    return [{"kind": k, "label": spec.label, "assurance": spec.assurance, "can_reply": spec.can_reply,
             "full_card": spec.full_card, "user_managed": spec.user_managed, "configured": ch.is_configured(k),
             "available": k in on} for k, spec in ch.SPECS.items()]
@router.get("/api/notifications")
def overview(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    p = prefs_svc.get_or_default(s, auth.org.id, auth.user.id)
    rows = s.exec(select(NotificationChannel).where(
        NotificationChannel.org_id == auth.org.id, NotificationChannel.user_id == auth.user.id,
        NotificationChannel.status != "revoked").order_by(NotificationChannel.priority, NotificationChannel.created_at)).all()
    return {"prefs": prefs_svc.prefs_out(p), "channels": [prefs_svc.channel_out(c) for c in rows],
            "available": _available(s, auth), "defaults": ladder.DEFAULT_LADDERS, "kind_defaults": ladder.KIND_DEFAULTS,
            "stakes": list(prefs_svc.STAKES)}
class QuietIn(BaseModel):
    start: str | None = Field(default=None, max_length=5)
    end: str | None = Field(default=None, max_length=5)
class PrefsIn(BaseModel):
    timezone: str | None = Field(default=None, max_length=60)
    quiet_hours: QuietIn | None = None
    per_kind: dict[str, Any] | None = None
    digest_at: str | None = Field(default=None, max_length=5)
    paused_until: str | None = None
    muted_extensyvs: dict[str, str] | None = None
    reply_max_stakes: Literal["low", "medium", "high"] | None = None
@router.put("/api/notifications/prefs")
def save_prefs(body: PrefsIn, request: Request, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    changes = body.model_dump(exclude_unset=True)
    if "quiet_hours" in changes and changes["quiet_hours"] is not None and not any(changes["quiet_hours"].values()):
        changes["quiet_hours"] = None
    p = prefs_svc.update_prefs(s, auth.org.id, auth.user.id, changes, ip_of(request))
    return prefs_svc.prefs_out(p)
class PreviewIn(BaseModel):
    kind: str = "decision_card"
    urgency: Literal["low", "normal", "high"] = "normal"
    minutes_left: float | None = Field(default=None, ge=1, le=60 * 24 * 30)
    per_kind: dict[str, Any] | None = None  # preview a ladder that is not saved yet
@router.post("/api/notifications/preview")
def preview(body: PreviewIn, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """The timeline of sends for a ping of this kind and urgency, as the person's ladder would run it."""
    p = prefs_svc.get_or_default(s, auth.org.id, auth.user.id)
    per_kind = ladder.validate_per_kind(body.per_kind) if body.per_kind is not None else p.per_kind
    available = ch.available_kinds(s, auth.org.id, auth.user.id)
    return {"steps": ladder.preview(per_kind, body.kind, body.urgency, body.minutes_left, available,
                                    app_settings.for_org(auth.org.id, "ping_escalation_minutes_max"))}
@router.get("/api/notifications/vapid")
def vapid(_: Auth = Depends(auth_context)):
    st = get_settings()
    return {"configured": ch.is_configured("push"), "public_key": st.vapid_public_key or None}
# ----------------------------------------------------------------------------------------------- channels
class ChannelIn(BaseModel):
    kind: Literal["push", "whatsapp", "sms", "voice"]
    address: str = Field(min_length=3, max_length=2000)
class CodeIn(BaseModel):
    code: str = Field(min_length=4, max_length=10)
class ChannelPatch(BaseModel):
    notify: bool | None = None
    reply: bool | None = None
    authorize: bool | None = None
    priority: int | None = Field(default=None, ge=0, le=20)
async def _send_code(kind: str, address: str, code: str) -> None:
    st = get_settings()
    text = f"Your Extensyv code is {code}. It expires in {prefs_svc.CODE_MINUTES} minutes. Never share it."
    try:
        if kind == "voice":
            await twilio.place_call(st, address, "Your Extensyv code is " + ", ".join(code) + ".")
        else:
            await twilio.send_message(st, kind, address, text)
    except twilio.TwilioError as e:
        raise Conflict(f"The code could not be sent: {e}") from e
@router.post("/api/notifications/channels", status_code=201)
async def add_channel(body: ChannelIn, request: Request, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    c, code = prefs_svc.add_channel(s, auth.org.id, auth.user.id, body.kind, body.address, ip_of(request))
    if code:
        try:
            await _send_code(body.kind, prefs_svc.address_of(c), code)
        except Conflict:
            prefs_svc.revoke_channel(s, auth.org.id, auth.user.id, c.id, ip_of(request))
            raise
    return prefs_svc.channel_out(c)
@router.post("/api/notifications/channels/{channel_id}/code")
async def resend_code(channel_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    c, code = prefs_svc.reissue_code(s, auth.org.id, auth.user.id, channel_id)
    await _send_code(c.kind, prefs_svc.address_of(c), code)
    return prefs_svc.channel_out(c)
@router.post("/api/notifications/channels/{channel_id}/verify")
def verify(channel_id: str, body: CodeIn, request: Request, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return prefs_svc.channel_out(prefs_svc.verify_channel(s, auth.org.id, auth.user.id, channel_id, body.code, ip_of(request)))
@router.patch("/api/notifications/channels/{channel_id}")
def patch_channel(channel_id: str, body: ChannelPatch, request: Request, auth: Auth = Depends(auth_context),
                  s: Session = Depends(get_session)):
    c = prefs_svc.update_channel(s, auth.org.id, auth.user.id, channel_id, body.model_dump(exclude_unset=True), ip_of(request))
    return prefs_svc.channel_out(c)
@router.delete("/api/notifications/channels/{channel_id}")
def remove_channel(channel_id: str, request: Request, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    return prefs_svc.channel_out(prefs_svc.revoke_channel(s, auth.org.id, auth.user.id, channel_id, ip_of(request)))
# ----------------------------------------------------------------------------------------------- pings
@router.get("/api/pings")
def my_pings(status: Literal["open", "all"] = "open", auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    q = select(Ping).where(Ping.org_id == auth.org.id, Ping.user_id == auth.user.id)
    if status == "open":
        q = q.where(Ping.status.in_(engine.OPEN))
    rows = s.exec(q.order_by(Ping.created_at.desc()).limit(100)).all()
    out = []
    for p in rows:
        ds = s.exec(select(PingDelivery).where(PingDelivery.ping_id == p.id, PingDelivery.rung >= 0)
                    .order_by(PingDelivery.created_at)).all()
        out.append(engine.ping_out(p, list(ds)))
    return out
class AckIn(BaseModel):
    ping_id: str | None = None
    ref_type: str | None = Field(default=None, max_length=30)
    ref_id: str | None = Field(default=None, max_length=80)
@router.post("/api/pings/ack")
def ack(body: AckIn, auth: Auth = Depends(auth_context)):
    """The person has opened it. The ladder stops climbing for it."""
    if not body.ping_id and not (body.ref_type and body.ref_id):
        raise Invalid("Send ping_id, or ref_type and ref_id")
    return {"acknowledged": engine.ack(auth.user.id, body.ping_id, body.ref_type, body.ref_id)}
# ----------------------------------------------------------------------------------------------- Twilio (public, signed)
def _url(request: Request) -> str:
    return get_settings().public_url.rstrip("/") + request.url.path
async def _form(request: Request) -> dict[str, str]:
    return {k: str(v) for k, v in (await request.form()).items()}
def _find_channel(kind: str, number: str) -> NotificationChannel | None:
    hint = ch.hint(kind, number)
    with tenancy.as_tenant(None), session_scope() as s:  # which organization owns the number is what we are finding out
        for c in s.exec(select(NotificationChannel).where(NotificationChannel.kind == kind, NotificationChannel.status == "active",
                                                          NotificationChannel.address_hint == hint)).all():
            if prefs_svc.address_of(c) == number:
                return c
    return None
@router.post("/integrations/twilio/inbound")
async def twilio_inbound(request: Request, rt: Runtime = Depends(runtime)):
    st = get_settings()
    form = await _form(request)
    if not twilio.verify_signature(st, _url(request), form, request.headers.get("X-Twilio-Signature")):
        raise Forbidden("Bad signature")
    try:
        kind, number, text = twilio.parse_inbound(form)
    except Invalid:
        return Response(twilio.twiml_reply("Unknown sender."), media_type="application/xml")
    channel = _find_channel(kind, number)
    if channel is None:
        return Response(twilio.twiml_reply("This number is not linked to an Extensyv account. Add it in Extensyv under Account."),
                        media_type="application/xml")
    now = utcnow()
    with tenancy.as_tenant(channel.org_id), session_scope() as s:
        deliveries = replies.open_deliveries(s, channel.user_id, kind, now)
    chosen, rest, problem = replies.pick(deliveries, text)
    if chosen is None:
        message = problem or "I did not understand that."
    else:
        ok, message = await replies.apply(rt, chosen, rest, channel)
        if ok:
            engine.ack(channel.user_id, ping_id=chosen.ping_id)
    return Response(twilio.twiml_reply(message), media_type="application/xml")
@router.post("/integrations/twilio/status")
async def twilio_status(request: Request):
    st = get_settings()
    form = await _form(request)
    if not twilio.verify_signature(st, _url(request), form, request.headers.get("X-Twilio-Signature")):
        raise Forbidden("Bad signature")
    sid = form.get("MessageSid") or form.get("CallSid") or ""
    state = (form.get("MessageStatus") or form.get("CallStatus") or "").lower()
    mapped = {"sent": "sent", "queued": "sent", "delivered": "delivered", "completed": "delivered", "read": "seen",
              "failed": "failed", "undelivered": "failed", "busy": "failed", "no-answer": "failed", "canceled": "failed"}.get(state)
    if not sid or not mapped:
        return {"ok": True}
    with tenancy.as_tenant(None), session_scope() as s:
        d = s.exec(select(PingDelivery).where(PingDelivery.provider_ref == sid)).first()
        if d is None:
            raise NotFound("Unknown message")
        if d.status != "seen":
            d.status = mapped
            now = utcnow()
            if mapped == "delivered":
                d.delivered_at = now
            if mapped == "seen":
                d.seen_at = now
            if mapped == "failed":
                d.error = (form.get("ErrorMessage") or form.get("ErrorCode") or state)[:300]
            s.add(d)
            s.commit()
    return {"ok": True}
_ = delivery
