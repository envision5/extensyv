"""The channels a ping can travel on, what each can show, and how much it is trusted.
assurance   how sure Extensyv is that the person on the other end is the person: `high` (a signed-in browser session, a
            Slack or Teams identity checked by the provider), `medium` (a phone number the person verified, a device),
            `low` (anything that can be forwarded or read over a shoulder).
full_card   the channel can show a decision card whole: the options, the recommendation (or "No consensus") and the
            strongest objection. Only such a channel may offer an answer to a decision, and only to a recommendation card.
can_reply   the person can answer inside the channel at all.
Reserved approvals ("authorize") need `high` assurance, so they are only ever completed in the app, Slack or Teams.
"""
from __future__ import annotations
import hashlib
import re
from dataclasses import dataclass
from sqlmodel import Session, select
from ..config import Settings, get_settings
from ..models import NotificationChannel, User
from ..services.errors import Invalid
ASSURANCE_RANK = {"low": 0, "medium": 1, "high": 2}
@dataclass(frozen=True)
class ChannelSpec:
    kind: str
    label: str
    assurance: str
    can_reply: bool
    full_card: bool
    user_managed: bool  # the person links it (a phone number, a browser) instead of it coming from their account
    address: str = ""  # phone | push | "" (no address)
SPECS: dict[str, ChannelSpec] = {s.kind: s for s in [
    ChannelSpec("in_app", "In the app", "high", True, True, False),
    ChannelSpec("email", "E-mail", "medium", False, False, False),
    ChannelSpec("slack", "Slack", "high", True, True, False),
    ChannelSpec("teams", "Microsoft Teams", "high", True, True, False),
    ChannelSpec("push", "Phone or browser notification", "medium", False, False, True, "push"),
    ChannelSpec("whatsapp", "WhatsApp", "medium", True, True, True, "phone"),
    ChannelSpec("sms", "Text message", "low", True, False, True, "phone"),
    ChannelSpec("voice", "Phone call", "low", False, False, True, "phone"),
]}
USER_MANAGED = tuple(k for k, s in SPECS.items() if s.user_managed)
DEFAULT_PRIVILEGES = {"notify": True, "reply": False, "authorize": False}
def is_configured(kind: str, st: Settings | None = None) -> bool:
    """Whether this server can use the channel at all (credentials present)."""
    st = st or get_settings()
    if kind == "push":
        return bool(st.vapid_private_key and st.vapid_public_key)
    if kind in ("whatsapp", "sms", "voice"):
        number = {"whatsapp": st.twilio_from_whatsapp, "sms": st.twilio_from_sms, "voice": st.twilio_from_voice}[kind]
        return bool(st.twilio_account_sid and st.twilio_auth_token and number)
    if kind == "email":
        return st.email_backend != "none"
    return True
PHONE_RE = re.compile(r"^\+[1-9]\d{6,14}$")
def normalize_phone(raw: str) -> str:
    cleaned = re.sub(r"[\s\-().]", "", raw or "")
    cleaned = cleaned.removeprefix("whatsapp:")
    if not PHONE_RE.match(cleaned):
        raise Invalid("Use the full number with the country code, for example +34 600 123 456")
    return cleaned
def normalize_address(kind: str, raw: str) -> str:
    spec = SPECS[kind]
    if spec.address == "phone":
        return normalize_phone(raw)
    if spec.address == "push":
        import json
        try:
            sub = json.loads(raw)
            ok = isinstance(sub.get("endpoint"), str) and sub["endpoint"].startswith("https://") \
                and isinstance(sub["keys"]["p256dh"], str) and isinstance(sub["keys"]["auth"], str)
        except (ValueError, KeyError, TypeError, AttributeError):
            ok = False
        if not ok:
            raise Invalid("That is not a push subscription")
        return json.dumps({"endpoint": sub["endpoint"], "keys": {"p256dh": sub["keys"]["p256dh"], "auth": sub["keys"]["auth"]}},
                          sort_keys=True)
    raise Invalid(f"{spec.label} has no address to link")
def address_hash(org_id: str, kind: str, normalized: str) -> str:
    return hashlib.sha256(f"{org_id}|{kind}|{normalized}".encode()).hexdigest()
def hint(kind: str, normalized: str) -> str:
    if SPECS[kind].address == "phone":
        return f"{normalized[:3]}{'•' * max(0, len(normalized) - 6)}{normalized[-3:]}"
    if SPECS[kind].address == "push":
        import json
        host = re.sub(r"^https://", "", json.loads(normalized)["endpoint"]).split("/")[0]
        return f"device via {host}"
    return ""
def active_channels(s: Session, org_id: str, user_id: str) -> list[NotificationChannel]:
    return list(s.exec(select(NotificationChannel).where(
        NotificationChannel.org_id == org_id, NotificationChannel.user_id == user_id, NotificationChannel.status == "active")
        .order_by(NotificationChannel.priority, NotificationChannel.created_at)).all())
def available_kinds(s: Session, org_id: str, user_id: str) -> set[str]:
    """Channels this person can be reached on right now."""
    from ..integrations import connections
    kinds = {"in_app"}
    user = s.get(User, user_id)
    if user and user.email and is_configured("email"):
        kinds.add("email")
    for p in ("slack", "teams"):
        if user and user.email and connections.active(s, org_id, p):
            kinds.add(p)
    kinds |= {c.kind for c in active_channels(s, org_id, user_id) if is_configured(c.kind)}
    return kinds
