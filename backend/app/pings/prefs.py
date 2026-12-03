"""A person's notification preferences and linked channels. Every change is audited (what changed, never a number or
address) and takes effect on pings that have not been sent yet, because the ladder is read when each rung is due."""
from __future__ import annotations
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta
from typing import Any
from sqlmodel import Session, select
from .. import crypto
from ..models import NotificationChannel, NotificationPrefs
from ..services import audit
from ..services.errors import Conflict, Forbidden, Invalid, NotFound
from ..util import iso, to_utc, utcnow
from . import channels as ch
from . import ladder
STAKES = ("low", "medium", "high")
CODE_MINUTES = 15
CODE_TRIES = 5
MAX_CHANNELS_PER_KIND = 3
def get(s: Session, org_id: str, user_id: str) -> NotificationPrefs | None:
    return s.exec(select(NotificationPrefs).where(NotificationPrefs.org_id == org_id,
                                                  NotificationPrefs.user_id == user_id)).first()
def has_custom(org_id: str, user_id: str) -> bool:
    """True when the person chose their own ladder or channels. Extensyv's older immediate Slack and e-mail messages then
    step aside and the ladder decides."""
    from ..db import session_scope
    with session_scope() as s:
        return get(s, org_id, user_id) is not None
def get_or_default(s: Session, org_id: str, user_id: str) -> NotificationPrefs:
    return get(s, org_id, user_id) or NotificationPrefs(org_id=org_id, user_id=user_id)
def paused(p: NotificationPrefs, extensyv_id: str | None, now: datetime) -> bool:
    if p.paused_until and to_utc(p.paused_until) > now:
        return True
    until = (p.muted_extensyvs or {}).get(extensyv_id or "")
    return bool(until) and to_utc(datetime.fromisoformat(until.replace("Z", "+00:00"))) > now
def prefs_out(p: NotificationPrefs) -> dict[str, Any]:
    return {"timezone": p.timezone, "quiet_hours": {"start": p.quiet_start, "end": p.quiet_end}
            if p.quiet_start and p.quiet_end else None, "per_kind": p.per_kind, "digest_at": p.digest_at,
            "paused_until": iso(p.paused_until), "muted_extensyvs": p.muted_extensyvs,
            "reply_max_stakes": p.reply_max_stakes, "customized": bool(p.id and p.updated_at)}
def update_prefs(s: Session, org_id: str, user_id: str, changes: dict[str, Any], ip: str | None = None) -> NotificationPrefs:
    p = get(s, org_id, user_id) or NotificationPrefs(org_id=org_id, user_id=user_id)
    changed: list[str] = []
    if "timezone" in changes:
        tz = str(changes["timezone"] or "UTC")
        try:
            ladder.ZoneInfo(tz)
        except Exception:  # noqa: BLE001
            raise Invalid(f"Unknown time zone: {tz}") from None
        p.timezone = tz
        changed.append("timezone")
    if "quiet_hours" in changes:
        q = changes["quiet_hours"]
        if q:
            ladder.parse_hhmm(q.get("start")), ladder.parse_hhmm(q.get("end"))
            if not q.get("start") or not q.get("end"):
                raise Invalid("Quiet hours need a start and an end")
            p.quiet_start, p.quiet_end = q["start"], q["end"]
        else:
            p.quiet_start = p.quiet_end = None
        changed.append("quiet_hours")
    if "per_kind" in changes:
        p.per_kind = ladder.validate_per_kind(changes["per_kind"])
        changed.append("per_kind")
    if "digest_at" in changes:
        ladder.parse_hhmm(changes["digest_at"])
        p.digest_at = changes["digest_at"]
        changed.append("digest_at")
    if "paused_until" in changes:
        v = changes["paused_until"]
        p.paused_until = to_utc(v if isinstance(v, datetime) else datetime.fromisoformat(str(v).replace("Z", "+00:00"))) if v else None
        changed.append("paused_until")
    if "muted_extensyvs" in changes:
        m = changes["muted_extensyvs"] or {}
        if not isinstance(m, dict) or len(m) > 100:
            raise Invalid("muted_extensyvs maps an Extensyv id to a time")
        p.muted_extensyvs = {str(k): str(v) for k, v in m.items() if v}
        changed.append("muted_extensyvs")
    if "reply_max_stakes" in changes:
        if changes["reply_max_stakes"] not in STAKES:
            raise Invalid(f"reply_max_stakes must be one of {list(STAKES)}")
        p.reply_max_stakes = changes["reply_max_stakes"]
        changed.append("reply_max_stakes")
    p.updated_at = utcnow()
    s.add(p)
    s.commit()
    s.refresh(p)
    audit.record(org_id, "notification_prefs_changed", user_id, target_id=user_id, payload={"fields": changed}, ip=ip)
    return p
# ----------------------------------------------------------------------------------------------- channels
def channel_out(c: NotificationChannel) -> dict[str, Any]:
    spec = ch.SPECS[c.kind]
    return {"id": c.id, "kind": c.kind, "label": spec.label, "hint": c.address_hint, "status": c.status,
            "verified": c.verified_at is not None, "privileges": {**ch.DEFAULT_PRIVILEGES, **(c.privileges or {})},
            "priority": c.priority, "assurance": spec.assurance, "can_reply": spec.can_reply, "full_card": spec.full_card,
            "created_at": iso(c.created_at)}
def _code_hash(channel_id: str, code: str) -> str:
    return hashlib.sha256(f"{channel_id}:{code}".encode()).hexdigest()
def add_channel(s: Session, org_id: str, user_id: str, kind: str, address: str, ip: str | None = None
                ) -> tuple[NotificationChannel, str | None]:
    """Link a channel. Returns it, and the verification code to send (None for a browser, which is verified by the
    signed-in session that registered it)."""
    if kind not in ch.USER_MANAGED:
        raise Invalid(f"{kind} cannot be linked: it comes with your account")
    if not ch.is_configured(kind):
        raise Conflict(f"{ch.SPECS[kind].label} is not set up on this server")
    normalized = ch.normalize_address(kind, address)
    h = ch.address_hash(org_id, kind, normalized)
    existing = list(s.exec(select(NotificationChannel).where(
        NotificationChannel.org_id == org_id, NotificationChannel.user_id == user_id, NotificationChannel.kind == kind,
        NotificationChannel.status != "revoked")).all())
    if any(c.address_hash == h for c in existing):
        raise Conflict("That is already linked")
    if len(existing) >= MAX_CHANNELS_PER_KIND:
        raise Conflict(f"You can link at most {MAX_CHANNELS_PER_KIND} of these")
    others = s.exec(select(NotificationChannel).where(NotificationChannel.address_hash == h,
                                                      NotificationChannel.status == "active")).first()
    if others is not None and others.user_id != user_id:
        raise Conflict("That number is already linked to another person")  # an inbound reply must map to one person
    c = NotificationChannel(org_id=org_id, user_id=user_id, kind=kind, address_enc=crypto.encrypt_secret(
        normalized, owner=user_id, purpose="channel"), address_hint=ch.hint(kind, normalized), address_hash=h,
        privileges=dict(ch.DEFAULT_PRIVILEGES), priority=len(existing))
    code = None
    if ch.SPECS[kind].address == "phone":
        code = f"{secrets.randbelow(10**6):06d}"
        c.code_hash, c.code_expires_at = _code_hash(c.id, code), utcnow() + timedelta(minutes=CODE_MINUTES)
    else:  # a browser: the signed-in session that holds the subscription is the proof
        c.status, c.verified_at = "active", utcnow()
    s.add(c)
    s.commit()
    s.refresh(c)
    audit.record(org_id, "notification_channel_added", user_id, target_id=c.id, payload={"kind": kind}, ip=ip)
    if c.status == "active":
        audit.record(org_id, "notification_channel_verified", user_id, target_id=c.id, payload={"kind": kind}, ip=ip)
    return c, code
def get_channel(s: Session, org_id: str, user_id: str, channel_id: str) -> NotificationChannel:
    c = s.get(NotificationChannel, channel_id)
    if c is None or c.org_id != org_id or c.user_id != user_id or c.status == "revoked":
        raise NotFound("Channel not found")
    return c
def reissue_code(s: Session, org_id: str, user_id: str, channel_id: str) -> tuple[NotificationChannel, str]:
    c = get_channel(s, org_id, user_id, channel_id)
    if c.status != "pending":
        raise Conflict("Already verified")
    code = f"{secrets.randbelow(10**6):06d}"
    c.code_hash, c.code_expires_at, c.code_attempts = _code_hash(c.id, code), utcnow() + timedelta(minutes=CODE_MINUTES), 0
    s.add(c)
    s.commit()
    return c, code
def verify_channel(s: Session, org_id: str, user_id: str, channel_id: str, code: str, ip: str | None = None
                   ) -> NotificationChannel:
    c = get_channel(s, org_id, user_id, channel_id)
    if c.status == "active":
        return c
    if not c.code_hash or not c.code_expires_at or to_utc(c.code_expires_at) < utcnow():
        raise Conflict("That code has expired: ask for a new one")
    if c.code_attempts >= CODE_TRIES:
        raise Conflict("Too many wrong codes: ask for a new one")
    c.code_attempts += 1
    ok = hmac.compare_digest(c.code_hash, _code_hash(c.id, (code or "").strip()))
    if not ok:
        s.add(c)
        s.commit()
        raise Invalid("That code is not right")
    c.status, c.verified_at, c.code_hash, c.code_expires_at = "active", utcnow(), None, None
    s.add(c)
    s.commit()
    s.refresh(c)
    audit.record(org_id, "notification_channel_verified", user_id, target_id=c.id, payload={"kind": c.kind}, ip=ip)
    return c
def update_channel(s: Session, org_id: str, user_id: str, channel_id: str, changes: dict[str, Any],
                   ip: str | None = None) -> NotificationChannel:
    c = get_channel(s, org_id, user_id, channel_id)
    spec = ch.SPECS[c.kind]
    priv = {**ch.DEFAULT_PRIVILEGES, **(c.privileges or {})}
    for key in ("notify", "reply", "authorize"):
        if key in changes and changes[key] is not None:
            want = bool(changes[key])
            if key == "reply" and want and not spec.can_reply:
                raise Invalid(f"{spec.label} cannot take an answer")
            if key == "authorize" and want and ch.ASSURANCE_RANK[spec.assurance] < ch.ASSURANCE_RANK["high"]:
                raise Forbidden(f"Approving a reserved action is only possible in the app, Slack or Teams, not on {spec.label}")
            priv[key] = want
    if not priv["notify"]:
        priv["reply"] = priv["authorize"] = False
    c.privileges = priv
    if changes.get("priority") is not None:
        c.priority = int(changes["priority"])
    s.add(c)
    s.commit()
    s.refresh(c)
    audit.record(org_id, "notification_channel_updated", user_id, target_id=c.id,
                 payload={"kind": c.kind, "privileges": priv, "priority": c.priority}, ip=ip)
    return c
def revoke_channel(s: Session, org_id: str, user_id: str, channel_id: str, ip: str | None = None) -> NotificationChannel:
    c = get_channel(s, org_id, user_id, channel_id)
    c.status, c.revoked_at, c.address_enc, c.code_hash = "revoked", utcnow(), "", None
    c.privileges = {"notify": False, "reply": False, "authorize": False}
    s.add(c)
    s.commit()
    audit.record(org_id, "notification_channel_revoked", user_id, target_id=c.id, payload={"kind": c.kind}, ip=ip)
    return c
def address_of(c: NotificationChannel) -> str:
    return crypto.decrypt_secret(c.address_enc, owner=c.user_id, purpose="channel")
