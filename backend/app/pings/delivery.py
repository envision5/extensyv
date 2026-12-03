"""Putting a ping on one channel. Each send writes a `PingDelivery` row with the hash of exactly the text shown, so the
ledger can say what a person saw when they answered inside a message.
What a channel carries follows its trust level (`channels.py`):
  every channel      the title, when an answer is due, and a link that opens the item in Extensyv
  a channel that can show a whole card and has replies switched on     the card itself and how to answer
Mandates, notes and what the agents argued never travel outside the app."""
from __future__ import annotations
import json
import logging
from datetime import datetime
from typing import Any
from sqlmodel import Session, select
from .. import tenancy
from ..config import get_settings
from ..db import session_scope
from ..events import hub
from ..models import NotificationChannel, NotificationPrefs, Ping, PingDelivery, User
from ..services import audit, notify
from ..util import iso, to_utc, utcnow
from . import channels as ch
from . import prefs as prefs_svc
from . import push, replies, twilio
log = logging.getLogger("extensyv.pings")
def link_for(ping: Ping) -> str:
    sep = "&" if "?" in ping.path else "?"
    return f"{get_settings().public_url.rstrip('/')}{ping.path}{sep}ping={ping.id}"
def _deadline(ping: Ping, tz: str) -> str:
    if not ping.respond_by:
        return ""
    from . import ladder
    local = to_utc(ping.respond_by).astimezone(ladder.zone(tz))
    return f"Respond by {local.strftime('%a %d %b, %H:%M')} ({tz})"
def minimal_text(ping: Ping, tz: str) -> str:
    lines = [ping.title]
    if d := _deadline(ping, tz):
        lines.append(d)
    lines.append(link_for(ping))
    return "\n".join(lines)
def card_text(view: dict[str, Any]) -> str:
    """The whole card, as a message: what the web card and the Slack card show."""
    p = view["payload"]
    return "\n".join(filter(None, [
        f"Decision needed: {view['decision_title']}", view.get("extensyv_title", ""), "",
        f"Summary: {p.get('summary', '')}", f"Recommendation: {p.get('recommendation', '')}",
        f"Strongest objection: {p.get('strongest_objection', '')}"]))
def compose(ping: Ping, spec: ch.ChannelSpec, tz: str, offer: replies.Offer | None) -> str:
    if offer is not None and (offer.card or offer.options or offer.free_text or offer.notes):
        head = card_text(offer.card) if offer.card else ping.title
        deadline = _deadline(ping, tz)
        return "\n".join(filter(None, [head, deadline, "", replies.render_offer(offer), f"Or open it: {link_for(ping)}"]))
    return minimal_text(ping, tz)
async def _send_chat(ping: Ping, provider: str, user_id: str, text: str) -> str:
    """Slack and Teams go through the integration outbox. Cards and check-ins reuse the interactive messages that
    already carry buttons; every other ping is a short message with a link."""
    from ..integrations import jobs
    with session_scope() as s, tenancy.as_tenant(ping.org_id):
        if ping.ref_type == "card":
            job = jobs.enqueue(ping.org_id, "chat_card", provider=provider, target_id=ping.ref_id, s=s, once=True,
                               payload={"card_id": ping.ref_id, "user_id": user_id})
        elif ping.ref_type == "checkin":
            from ..models import CheckIn
            c = s.get(CheckIn, ping.ref_id)
            job = jobs.enqueue(ping.org_id, "chat_checkin", provider=provider, target_id=ping.ref_id, s=s, once=True,
                               payload={"checkin_id": ping.ref_id, "user_id": user_id,
                                        "question": c.question if c else ping.title})
        else:
            job = jobs.enqueue(ping.org_id, "chat_ping", provider=provider, target_id=ping.id, s=s, once=True,
                               payload={"user_id": user_id, "title": ping.title, "text": text, "link": link_for(ping)})
    return job or ""
async def send(ping_id: str, channel_kind: str, rung: int, *, digest: list[Ping] | None = None) -> PingDelivery:
    """Send one ping on one channel. Never raises: a failure is a failed delivery the ladder reads."""
    st = get_settings()
    with session_scope() as s, tenancy.as_tenant(None):
        ping = s.get(Ping, ping_id)
        user = s.get(User, ping.user_id)
        prefs = prefs_svc.get(s, ping.org_id, ping.user_id)
        tz = prefs.timezone if prefs else "UTC"
        spec = ch.SPECS[channel_kind]
        row = None
        if spec.user_managed:
            rows = [c for c in ch.active_channels(s, ping.org_id, ping.user_id) if c.kind == channel_kind]
            row = rows[0] if rows else None
        privileges = {**ch.DEFAULT_PRIVILEGES, **(row.privileges if row else {})}
        if channel_kind in ("slack", "teams", "in_app"):
            privileges["reply"] = True  # the interactive messages and the app have always carried the answer buttons
        offer = replies.build_offer(s, ping, spec, privileges, prefs) if row is not None or channel_kind in ("slack", "teams") \
            else None
        text = compose(ping, spec, tz, offer if channel_kind in ("whatsapp", "sms") else None)
        d = PingDelivery(org_id=ping.org_id, ping_id=ping.id, user_id=ping.user_id, channel_kind=channel_kind,
                         channel_id=row.id if row else None, rung=rung, rendered_hash=replies.rendered_hash(text))
        if offer is not None and not offer.empty() and channel_kind in ("whatsapp", "sms"):
            d.meta = {"reply": {"code": offer.code, "options": offer.options, "free_text": offer.free_text}}
        s.add(d)
        s.commit()
        s.refresh(d)
        # copy out what the send needs, so no session is held across the network call
        snap = {"org_id": ping.org_id, "user_id": ping.user_id, "title": ping.title, "urgency": ping.urgency,
                "extensyv_id": ping.extensyv_id, "path": ping.path, "email": user.email if user else None,
                "address": prefs_svc.address_of(row) if row else None, "row_id": row.id if row else None,
                "notify_on": privileges["notify"]}
        link = link_for(ping)
        ping_copy = Ping(**{k: getattr(ping, k) for k in ("id", "org_id", "user_id", "kind", "ref_type", "ref_id", "extensyv_id",
                                                           "title", "path", "urgency", "respond_by")})
    status, ref, error = "failed", None, None
    try:
        if not snap["notify_on"]:
            error = "this channel is switched off"
        elif channel_kind == "in_app":
            hub.publish({"type": "ping", "ping_id": ping.id, "title": snap["title"], "path": snap["path"],
                         "urgency": snap["urgency"]}, snap["extensyv_id"], {snap["user_id"]})
            status = "delivered"
        elif channel_kind == "email":
            if not snap["email"]:
                error = "no e-mail address"
            else:
                subject = ("Reminder: " if rung > 0 else "") + snap["title"]
                notify.enqueue(snap["email"], subject[:200], minimal_text(ping_copy, tz), snap["org_id"])
                status = "sent"
        elif channel_kind in ("slack", "teams"):
            ref = await _send_chat(ping_copy, channel_kind, snap["user_id"], text)
            status, error = ("sent", None) if ref else ("failed", "could not be queued")
        elif channel_kind == "push":
            sub = json.loads(snap["address"])
            code = await push.send(sub, {"title": snap["title"], "path": link, "ping_id": ping.id}, st,
                                   urgency=snap["urgency"])
            if code in (404, 410):
                with session_scope() as s2, tenancy.as_tenant(snap["org_id"]):
                    prefs_svc.revoke_channel(s2, snap["org_id"], snap["user_id"], snap["row_id"])
                error = "the device no longer accepts notifications"
            elif 200 <= code < 300:
                status = "sent"
            else:
                error = f"the push service answered HTTP {code}"
        elif channel_kind in ("whatsapp", "sms"):
            cb = f"{st.public_url.rstrip('/')}/integrations/twilio/status"
            ref = await twilio.send_message(st, channel_kind, snap["address"], text, cb)
            status = "sent"
        elif channel_kind == "voice":
            ref = await twilio.place_call(st, snap["address"], f"Extensyv. {snap['title']}. Open the Extensyv app to respond.")
            status = "sent"
        else:
            error = "unknown channel"
    except twilio.TwilioError as e:
        error = str(e)[:300]
    except Exception as e:  # noqa: BLE001 - a channel failing must never stop the ladder
        log.warning("ping %s on %s failed: %s", ping.id, channel_kind, e)
        error = f"{type(e).__name__}: {str(e)[:200]}"
    with session_scope() as s:
        d = s.get(PingDelivery, d.id)
        d.status, d.provider_ref, d.error, d.sent_at = status, ref, error, utcnow()
        if status == "delivered":
            d.delivered_at = utcnow()
        s.add(d)
        s.commit()
        s.refresh(d)
    return d
async def send_digest(user_id: str, org_id: str, pings: list[Ping], channel_kind: str, tz: str) -> None:
    """One e-mail (or in-app notice) that lists what is waiting, instead of a message for each."""
    lines = [f"{len(pings)} thing(s) are waiting for you in Extensyv:", ""]
    for p in pings:
        lines.append(f"- {p.title}  {link_for(p)}")
    text = "\n".join(lines)
    with session_scope() as s:
        user = s.get(User, user_id)
        email = user.email if user else None
    status, error = "failed", None
    if channel_kind == "email" and email:
        notify.enqueue(email, f"{len(pings)} thing(s) waiting for you", text, org_id)
        status = "sent"
    elif channel_kind == "in_app":
        hub.publish({"type": "ping_digest", "count": len(pings)}, None, {user_id})
        status = "delivered"
    else:
        error = "no way to send the digest"
    with session_scope() as s:
        for p in pings:
            s.add(PingDelivery(org_id=org_id, ping_id=p.id, user_id=user_id, channel_kind=channel_kind, rung=-1,
                               status=status, error=error, rendered_hash=replies.rendered_hash(text), sent_at=utcnow()))
        s.commit()
def delivery_out(d: PingDelivery) -> dict[str, Any]:
    return {"id": d.id, "channel": d.channel_kind, "rung": d.rung, "status": d.status, "error": d.error,
            "sent_at": iso(d.sent_at), "delivered_at": iso(d.delivered_at), "seen_at": iso(d.seen_at)}
_ = (datetime, select, Session, NotificationChannel, NotificationPrefs, audit)  # imported for type use by callers
