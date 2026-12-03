"""Answering inside a message. A reply is a person deciding, so it follows the same rules as the web app:
- the message shows what the web shows: for a decision, the whole card (options, the recommendation, the strongest
  objection). A channel that cannot show the whole card never offers an answer to a decision.
- only a `recommendation` card, never a `disagreement` card, and only when its stakes are at or below what the person
  allowed (`reply_max_stakes`), and only on a channel where they turned replies on.
- the answer goes through the same functions as the app (`cards.respond`, check-in answers, flow steps), which check
  authority themselves. The ledger gets one more event naming the channel and the hash of what was rendered.
- approving a reserved action is never done by reply.
"""
from __future__ import annotations
import hashlib
import logging
import re
import secrets
from dataclasses import dataclass, field
from datetime import timedelta
from typing import TYPE_CHECKING, Any
from sqlmodel import Session, select
from ..db import session_scope
from ..models import Card, CheckIn, FlowStep, NotificationChannel, NotificationPrefs, Ping, PingDelivery
from ..services import ledger
from . import channels as ch
if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime
log = logging.getLogger("extensyv.pings")
STAKES_RANK = {"low": 0, "medium": 1, "high": 2}
OPEN_FOR = timedelta(hours=72)
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
@dataclass
class Offer:
    """What a person may answer, and how it is shown."""
    code: str
    options: dict[str, dict[str, Any]] = field(default_factory=dict)  # "1" -> {"action": ..., "label": ...}
    free_text: dict[str, Any] | None = None  # a free-text answer is allowed: {"action": "checkin_text"}
    notes: list[str] = field(default_factory=list)  # why an answer is not offered, shown to the person
    card: dict[str, Any] | None = None  # the card view to render in full
    def empty(self) -> bool:
        return not self.options and not self.free_text
def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))
def _allowed_stakes(prefs: NotificationPrefs | None, stakes: str) -> bool:
    cap = (prefs.reply_max_stakes if prefs else "low") or "low"
    return STAKES_RANK.get(stakes, 2) <= STAKES_RANK.get(cap, 0)
def build_offer(s: Session, ping: Ping, spec: ch.ChannelSpec, privileges: dict[str, bool],
                prefs: NotificationPrefs | None) -> Offer | None:
    """None when this channel, this person or this kind of ping takes no answer."""
    if not (spec.can_reply and privileges.get("reply")):
        return None
    offer = Offer(code=new_code())
    if ping.ref_type == "card" and ping.kind == "decision_card":
        from ..services import cards as cards_svc
        card = s.get(Card, ping.ref_id)
        if card is None or card.status != "pending":
            return None
        view = cards_svc.view(s, card)
        p = card.payload
        if not spec.full_card:
            offer.notes.append("This message cannot show the whole card, so open it in Extensyv to decide.")
            return offer
        if p.get("card_type") == "disagreement" or card.card_type == "disagreement":
            offer.notes.append("The agents are split. Open the card in Extensyv: it needs the full picture.")
            return offer
        if not _allowed_stakes(prefs, p.get("stakes", "high")):
            offer.notes.append(f"The stakes are {p.get('stakes', 'high')}, above what you allowed here. Open it in Extensyv.")
            return offer
        rec = p.get("recommended_option_id")
        label = next((a["label"] for a in p.get("options", []) if a.get("option_id") == rec), None)
        if not rec or not label:
            return offer
        blockers = (view.get("blockers") or {}).get(rec) or []
        if blockers:
            offer.notes.append("It cannot be approved yet: " + "; ".join(blockers))
            return offer
        offer.card = view
        offer.options["1"] = {"action": "approve_card", "card_id": card.id, "option_id": rec, "label": label}
        return offer
    if ping.ref_type == "checkin":
        c = s.get(CheckIn, ping.ref_id)
        if c is None or c.status not in ("pending", "defaulted"):
            return None
        for i, o in enumerate(c.options or [], 1):
            offer.options[str(i)] = {"action": "checkin", "checkin_id": c.id, "answer": o, "label": o}
        offer.free_text = {"action": "checkin_text", "checkin_id": c.id}
        return offer
    if ping.ref_type == "flow_step" and ping.kind == "flow_step":
        st = s.get(FlowStep, ping.ref_id)
        if st is None or st.status != "awaiting_human":
            return None
        if st.kind == "approval" and (st.hold or {}).get("classes"):
            offer.notes.append("This approval is reserved for a person in Extensyv, Slack or Teams.")
            return offer
        answers = {"approval": [("approve", "Approve"), ("reject", "Reject")], "check": [("yes", "Yes"), ("no", "No")]}.get(
            st.kind, [("done", "Mark done")])
        for i, (a, label) in enumerate(answers, 1):
            offer.options[str(i)] = {"action": "flow_step", "step_id": st.id, "answer": a, "label": label}
        return offer
    return None
def render_offer(offer: Offer, ref: str | None = None) -> str:
    lines = list(offer.notes)
    for key, o in offer.options.items():
        lines.append(f"Reply {offer.code} {key} to: {o['label']}" if ref == "code" else f"Reply {key} to: {o['label']}")
    if offer.free_text:
        lines.append(f"Or reply {offer.code} followed by your answer.")
    if offer.options or offer.free_text:
        lines.append(f"(ref {offer.code})")
    return "\n".join(lines)
def rendered_hash(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()
# ----------------------------------------------------------------------------------------------- inbound
_TOKEN = re.compile(r"^\s*([A-Za-z0-9]{4})\s+(.*)$", re.S)
def open_deliveries(s: Session, user_id: str, channel_kind: str, now) -> list[PingDelivery]:  # noqa: ANN001
    rows = s.exec(select(PingDelivery, Ping).where(
        PingDelivery.user_id == user_id, PingDelivery.channel_kind == channel_kind, PingDelivery.ping_id == Ping.id,
        Ping.status.in_(["pending", "acknowledged"]), PingDelivery.status != "failed",
        PingDelivery.created_at >= now - OPEN_FOR).order_by(PingDelivery.created_at.desc())).all()
    return [d for d, _ in rows if (d.meta or {}).get("reply")]
def pick(deliveries: list[PingDelivery], text: str) -> tuple[PingDelivery | None, str, str | None]:
    """(delivery, the rest of the text, a problem to tell the person)."""
    if not deliveries:
        return None, text, "There is nothing waiting for an answer here. Open Extensyv to see what needs you."
    m = _TOKEN.match(text)
    if m:
        code = m.group(1).upper()
        hit = next((d for d in deliveries if d.meta["reply"]["code"] == code), None)
        if hit:
            return hit, m.group(2).strip(), None
    if len(deliveries) == 1:
        return deliveries[0], text.strip(), None
    codes = ", ".join(d.meta["reply"]["code"] for d in deliveries[:5])
    return None, text, f"More than one thing is waiting. Start your reply with the ref code ({codes})."
async def apply(rt: "Runtime", delivery: PingDelivery, text: str, channel: NotificationChannel) -> tuple[bool, str]:
    """Carry out an answer. Returns (ok, what to tell the person)."""
    from ..flows import engine as flows_engine
    from ..integrations import chat
    from ..orchestrator.authority import AuthorityError
    from ..services.errors import ServiceError
    reply = delivery.meta["reply"]
    options = reply.get("options", {})
    text = text.strip()
    choice = options.get(text.split()[0]) if text else None
    free = reply.get("free_text")
    note = text.split(None, 1)[1] if choice and len(text.split(None, 1)) > 1 else None
    if choice is None and free and text:
        choice, note = {**free, "answer": text}, None
    if choice is None:
        keys = ", ".join(options) or "your answer"
        return False, f"I did not understand that. Reply with {keys}, or open Extensyv."
    action = choice["action"]
    with session_scope() as s:
        ping = s.get(Ping, delivery.ping_id)
        prefs = s.exec(select(NotificationPrefs).where(NotificationPrefs.org_id == ping.org_id,
                                                       NotificationPrefs.user_id == ping.user_id)).first()
        priv = {**ch.DEFAULT_PRIVILEGES, **(channel.privileges or {})}
        org_id, user_id = ping.org_id, ping.user_id
    if not priv.get("reply") or channel.status != "active":  # revoked or switched off since the message went out
        return False, "Answering here is switched off. Open Extensyv to answer."
    try:
        if action == "approve_card":
            with session_scope() as s:  # re-check at answer time: the card may have changed since the message
                card = s.get(Card, choice["card_id"])
                fresh = build_offer(s, s.get(Ping, delivery.ping_id), ch.SPECS[channel.kind], priv, prefs)
            if card is None or fresh is None or "1" not in fresh.options or \
                    fresh.options["1"]["option_id"] != choice["option_id"]:
                return False, "That card has changed. Open it in Extensyv."
            ok, msg, _ = await chat.respond_card(rt, org_id, user_id, choice["card_id"], "approve", choice["option_id"], note)
            if ok:
                ledger.record(card.extensyv_id, "card_answered_via_channel", user_id, {
                    "card_id": card.id, "channel": channel.kind, "assurance": ch.SPECS[channel.kind].assurance,
                    "delivery_id": delivery.id, "rendered_hash": delivery.rendered_hash, "option_id": choice["option_id"]},
                    card.decision_id)
        elif action in ("checkin", "checkin_text"):
            ok, msg = chat.answer_checkin(org_id, choice["checkin_id"], user_id, choice["answer"] if action == "checkin" else text)
        elif action == "flow_step":
            from .. import tenancy
            with tenancy.as_tenant(org_id):
                flows_engine.answer_step(choice["step_id"], user_id, choice["answer"], note)
            ok, msg = True, "Done. Thank you."
        else:
            return False, "I did not understand that."
    except AuthorityError as e:
        return False, f"Not allowed: {e.reason}"
    except ServiceError as e:
        return False, e.message
    except Exception:  # noqa: BLE001 - never leave a person without an answer
        log.exception("reply failed")
        return False, "Something went wrong. Open Extensyv to answer."
    return ok, msg
