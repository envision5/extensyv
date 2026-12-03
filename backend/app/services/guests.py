"""External guests: people outside the organization (customers, vendors, partners, candidates) invited to ONE Extensyv.

A guest has a Membership with role "guest" (status active) in the inviting organization plus one GuestGrant per
Extensyv. Every request of a guest is confined to the Extensyvs with a live grant (not revoked, not expired): the
request dependency (api/deps.py) refuses other Extensyvs, the directory shows only co-participants, and admin, audit,
the organization-wide ledger, the document library and integrations are closed. Guests sign in with a single-use
magic link (15 minutes, only its SHA-256 is stored); a guest session lives `guest_session_hours`.
A guest is never a decider, approver or veto holder. SSO/JIT never creates guest memberships (services/orgs.py).
"""
from __future__ import annotations

import re
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import update
from sqlmodel import Session, select

from ..config import get_settings
from ..events import hub
from ..models import GUEST_LEVELS, Decision, GuestGrant, MagicLinkToken, Mandate, Extensyv, Membership, User
from ..util import iso, random_token, sha256_hex, to_utc, utcnow
from . import audit, ledger, notify, sessions
from .errors import Conflict, Forbidden, Invalid, NotFound

if TYPE_CHECKING:  # pragma: no cover
    from ..agents.agent_token import AgentScope
    from ..api.deps import Auth


def is_guest(membership: Membership | None) -> bool:
    return membership is not None and membership.role == "guest"


def _live(g: GuestGrant) -> bool:
    return g.revoked_at is None and to_utc(g.expires_at) > utcnow()


def live_grants(s: Session, org_id: str, user_id: str) -> list[GuestGrant]:
    rows = s.exec(select(GuestGrant).where(GuestGrant.org_id == org_id, GuestGrant.user_id == user_id,
                                           GuestGrant.revoked_at.is_(None))).all()
    return [g for g in rows if _live(g)]


def live_grant(s: Session, extensyv_id: str, user_id: str) -> GuestGrant | None:
    g = s.exec(select(GuestGrant).where(GuestGrant.extensyv_id == extensyv_id, GuestGrant.user_id == user_id)).first()
    return g if g and _live(g) else None


def allowed_extensyvs(s: Session, auth: "Auth") -> set[str] | None:
    """The Extensyvs a guest may open, or None when the caller is not a guest (members are limited by mandates)."""
    if not is_guest(auth.membership):
        return None
    cached = getattr(auth, "guest_extensyvs", None)
    if cached is not None:
        return set(cached)
    return {g.extensyv_id for g in live_grants(s, auth.org.id, auth.user.id)}


def is_guest_user(s: Session, org_id: str, user_id: str) -> bool:
    from .orgs import get_membership
    return is_guest(get_membership(s, org_id, user_id))


# ----------------------------------------------------------------------------------------------- invitation checks
def check_invitable(s: Session, org_id: str, extensyv_id: str | None, user_id: str, level: str | None) -> None:
    """Member-invite paths (Extensyv creation, POST /api/extensyvs/{id}/invite): a guest can only be added to an Extensyv
    they hold a live grant for, and never as decider."""
    if not is_guest_user(s, org_id, user_id):
        return
    if level == "decider":
        raise Invalid("A guest cannot be a decider")
    if extensyv_id is None or live_grant(s, extensyv_id, user_id) is None:
        raise Invalid(f"Unknown user {user_id}")


def check_not_decider(s: Session, org_id: str, user_ids: list[str | None], what: str = "decider") -> None:
    for uid in user_ids:
        if uid and is_guest_user(s, org_id, uid):
            raise Invalid(f"A guest cannot be a {what}")


# ----------------------------------------------------------------------------------------------- invite / revoke
def _may_manage(auth: "Auth", extensyv: Extensyv) -> bool:
    return not is_guest(auth.membership) and (auth.user.id == extensyv.owner_id or auth.is_admin)


def invite_guest(s: Session, auth: "Auth", extensyv: Extensyv, *, email: str, name: str = "",
                 authority_level: str = "consulted", expires_in_days: int | None = None,
                 ip: str | None = None) -> GuestGrant:
    from .orgs import ensure_user, get_membership, norm_email
    st = get_settings()
    if not _may_manage(auth, extensyv):
        raise Forbidden("Only the Extensyv's owner or an organization admin can invite guests")
    if authority_level not in GUEST_LEVELS:
        raise Invalid(f"authority_level must be one of {list(GUEST_LEVELS)} (a guest is never a decider)")
    days = st.guest_default_days if expires_in_days is None else expires_in_days
    if not 1 <= days <= st.guest_max_days:
        raise Invalid(f"expires_in_days must be between 1 and {st.guest_max_days}")
    if extensyv.status != "setup":
        raise Conflict("Invitations are closed once mandates are locked")
    email = norm_email(email)
    user = ensure_user(s, email, name)
    if user.status != "active":
        raise Conflict("That account is not active")
    membership = get_membership(s, extensyv.org_id, user.id)
    if membership and not is_guest(membership):
        raise Conflict("That person is a member of this organization; invite them as a participant instead")
    if membership is None:
        from .orgs import add_member
        membership = add_member(s, extensyv.org_id, user, role="guest", source="guest", invited_by=auth.user.id)
    elif membership.status != "active":
        membership.status, membership.updated_at = "active", utcnow()
        s.add(membership)
    expires = utcnow() + timedelta(days=days)
    grant = s.exec(select(GuestGrant).where(GuestGrant.extensyv_id == extensyv.id, GuestGrant.user_id == user.id)).first()
    if grant is None:
        grant = GuestGrant(org_id=extensyv.org_id, extensyv_id=extensyv.id, user_id=user.id, invited_by=auth.user.id,
                           authority_level=authority_level, expires_at=expires)
    else:
        grant.revoked_at, grant.revoked_by, grant.expires_at = None, None, expires
        grant.authority_level, grant.invited_by = authority_level, auth.user.id
    s.add(grant)
    mandate = s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv.id, Mandate.user_id == user.id)).first()
    if mandate is None:
        mandate = Mandate(extensyv_id=extensyv.id, user_id=user.id, authority_level=authority_level)
    else:
        mandate.authority_level, mandate.agent_state = authority_level, "active"
    s.add(mandate)
    s.commit()
    s.refresh(grant)
    ledger.record(extensyv.id, "participant_invited", auth.user.id,
                  {"user_id": user.id, "authority_level": authority_level, "guest": True,
                   "expires_at": iso(grant.expires_at)})
    audit.record(extensyv.org_id, "guest_invited", auth.user.id, target_id=user.id,
                 payload={"extensyv_id": extensyv.id, "authority_level": authority_level, "expires_in_days": days},
                 ip=ip)
    send_magic_link(s, grant, inviter=auth.user, extensyv=extensyv)
    hub.publish({"type": "extensyv_updated"}, extensyv.id)
    return grant


def revoke_guest(s: Session, auth: "Auth", extensyv: Extensyv, user_id: str, ip: str | None = None) -> GuestGrant:
    grant = s.exec(select(GuestGrant).where(GuestGrant.extensyv_id == extensyv.id, GuestGrant.user_id == user_id)).first()
    if grant is None:
        raise NotFound("Guest not found")
    if not (_may_manage(auth, extensyv) or (not is_guest(auth.membership) and grant.invited_by == auth.user.id)):
        raise Forbidden("Only the Extensyv's owner, the inviter or an organization admin can revoke a guest")
    if grant.revoked_at is None:
        grant.revoked_at, grant.revoked_by = utcnow(), auth.user.id
        s.add(grant)
    mandate = s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv.id, Mandate.user_id == user_id)).first()
    if mandate is not None and mandate.agent_state != "frozen":  # the agent stops speaking for an ex-guest
        mandate.agent_state = "frozen"
        s.add(mandate)
    for t in s.exec(select(MagicLinkToken).where(MagicLinkToken.user_id == user_id,
                                                 MagicLinkToken.extensyv_id == extensyv.id,
                                                 MagicLinkToken.used_at.is_(None))).all():
        t.used_at = utcnow()
        s.add(t)
    s.commit()
    revoked = sessions.revoke_user(s, user_id, org_id=extensyv.org_id)
    ledger.record(extensyv.id, "guest_revoked", auth.user.id, {"user_id": user_id})
    audit.record(extensyv.org_id, "guest_revoked", auth.user.id, target_id=user_id,
                 payload={"extensyv_id": extensyv.id, "sessions_revoked": revoked}, ip=ip)
    hub.publish({"type": "extensyv_updated"}, extensyv.id)
    return grant


def grant_out(g: GuestGrant, user: User | None) -> dict[str, Any]:
    status = "revoked" if g.revoked_at else ("active" if _live(g) else "expired")
    return {"user_id": g.user_id, "name": user.name if user else g.user_id, "email": user.email if user else None,
            "extensyv_id": g.extensyv_id, "authority_level": g.authority_level, "invited_by": g.invited_by,
            "created_at": iso(g.created_at), "expires_at": iso(g.expires_at), "revoked_at": iso(g.revoked_at),
            "last_login_at": iso(g.last_login_at), "status": status}


def list_guests(s: Session, extensyv_id: str) -> list[dict[str, Any]]:
    grants = s.exec(select(GuestGrant).where(GuestGrant.extensyv_id == extensyv_id).order_by(GuestGrant.created_at)).all()
    users = {u.id: u for u in s.exec(select(User).where(User.id.in_([g.user_id for g in grants] or [""]))).all()}
    return [grant_out(g, users.get(g.user_id)) for g in grants]


# ----------------------------------------------------------------------------------------------- magic links
def send_magic_link(s: Session, grant: GuestGrant, *, inviter: User | None = None,
                    extensyv: Extensyv | None = None) -> str:
    """Issue a fresh single-use link for `grant` and e-mail it. Returns the token (callers never log it)."""
    st = get_settings()
    extensyv = extensyv or s.get(Extensyv, grant.extensyv_id)
    user = s.get(User, grant.user_id)
    token = random_token(32)
    s.add(MagicLinkToken(id=sha256_hex(token), org_id=grant.org_id, extensyv_id=grant.extensyv_id,
                         user_id=grant.user_id,
                         expires_at=utcnow() + timedelta(minutes=st.guest_magic_link_minutes)))
    s.commit()
    who = inviter.name if inviter else "Someone"
    link = notify._link(f"/auth/magic?token={token}")  # noqa: SLF001 - same link builder as other e-mails
    notify.enqueue(user.email if user else None, f"You're invited to \"{extensyv.title}\" on Extensyv",
                   f"{who} invited you as a guest to \"{extensyv.title}\".\nYour agent will represent you; tell it "
                   f"what matters to you.\n\nSign in (this link works once, for {st.guest_magic_link_minutes} "
                   f"minutes):\n{link}\n\nYour access ends {iso(grant.expires_at)}.\n", grant.org_id)
    return token


def request_magic_link(s: Session, email: str) -> None:
    """A guest asks for a new link. Silent whatever happens, so the endpoint does not reveal who is a guest."""
    from .orgs import get_user_by_email
    if not email or "@" not in email or len(email) > 254:
        return
    user = get_user_by_email(s, email)
    if not user or user.status != "active":
        return
    grants = [g for g in s.exec(select(GuestGrant).where(GuestGrant.user_id == user.id,
                                                         GuestGrant.revoked_at.is_(None))).all() if _live(g)]
    for g in sorted(grants, key=lambda g: to_utc(g.created_at), reverse=True)[:3]:
        if is_guest_user(s, g.org_id, user.id):
            send_magic_link(s, g)


class MagicLinkInvalid(Exception):
    pass


def redeem_magic_link(s: Session, token: str | None) -> tuple[GuestGrant, User]:
    """Consume a link (atomically, so it works exactly once) and return the live grant it opens."""
    if not token or len(token) > 200 or not re.fullmatch(r"[A-Za-z0-9_\-]+", token):
        raise MagicLinkInvalid("invalid")
    digest = sha256_hex(token)
    row = s.get(MagicLinkToken, digest)
    if row is None:
        raise MagicLinkInvalid("invalid")
    if row.used_at is not None:
        raise MagicLinkInvalid("used")
    if to_utc(row.expires_at) <= utcnow():
        raise MagicLinkInvalid("expired")
    claimed = s.execute(update(MagicLinkToken).where(MagicLinkToken.id == digest, MagicLinkToken.used_at.is_(None))
                        .values(used_at=utcnow())).rowcount
    s.commit()
    if not claimed:
        raise MagicLinkInvalid("used")
    grant = live_grant(s, row.extensyv_id, row.user_id)
    user = s.get(User, row.user_id)
    from .orgs import get_membership
    membership = get_membership(s, row.org_id, row.user_id)
    if grant is None or user is None or user.status != "active" or not is_guest(membership) \
            or membership.status != "active":
        raise MagicLinkInvalid("revoked")
    grant.last_login_at = user.last_login_at = utcnow()
    s.add(grant)
    s.add(user)
    s.commit()
    return grant, user


# ----------------------------------------------------------------------------------------------- request policy
_EXTENSYV = re.compile(r"^/api/extensyvs/([^/]+)(/.*)?$")
_DECISION = re.compile(r"^/api/decisions/([^/]+)(/.*)?$")
_GUEST_PATHS = (
    re.compile(r"^/api/me$"), re.compile(r"^/api/me/sessions(/revoke-others)?$"), re.compile(r"^/api/me/org$"),
    re.compile(r"^/api/me/export$"), re.compile(r"^/api/users$"), re.compile(r"^/api/extensyvs$"),
    re.compile(r"^/api/cards(/[^/]+(/respond)?)?$"), re.compile(r"^/api/checkins(/[^/]+/answer)?$"),
    re.compile(r"^/api/trust(/.*)?$"),
)


def enforce_request(s: Session, auth: "Auth", method: str, path: str) -> None:
    """Allow-list for guest requests. Anything not listed (admin, audit, /api/ledger, library documents,
    integrations, SCIM, ...) is refused; Extensyv and decision paths must name a granted Extensyv."""
    allowed = allowed_extensyvs(s, auth) or set()
    path = path.rstrip("/") or "/"
    m = _EXTENSYV.match(path)
    if m:
        if m.group(1) not in allowed:
            raise NotFound("Extensyv not found")
        return
    m = _DECISION.match(path)
    if m:
        d = s.get(Decision, m.group(1))
        if d is None or d.extensyv_id not in allowed:
            raise NotFound("Decision not found")
        return
    if path == "/api/extensyvs" and method != "GET":
        raise Forbidden("Guests cannot create Extensyvs")
    if any(p.match(path) for p in _GUEST_PATHS):
        return
    raise Forbidden("Guests can only open the Extensyv they were invited to")


def enforce_body(s: Session, auth: "Auth", method: str, path: str, body: Any) -> None:
    """Member-invite paths: no guest without a grant for that Extensyv, and no guest as decider/approver/veto."""
    if method != "POST" or not isinstance(body, dict):
        return
    org = auth.org.id
    if path == "/api/extensyvs":
        for inv in body.get("invitees") or []:
            if isinstance(inv, dict) and isinstance(inv.get("user_id"), str):
                check_invitable(s, org, None, inv["user_id"], inv.get("authority_level"))
        cfg = body.get("format_config")
        if isinstance(cfg, dict) and isinstance(cfg.get("decider_id"), str):
            check_not_decider(s, org, [cfg["decider_id"]])
        for d in body.get("decisions") or []:
            if isinstance(d, dict):
                _check_decision_body(s, org, d)
        return
    m = _EXTENSYV.match(path)
    if not m:
        return
    rest = m.group(2) or ""
    if rest == "/invite" and isinstance(body.get("user_id"), str):
        check_invitable(s, org, m.group(1), body["user_id"], body.get("authority_level", "consulted"))
    elif rest == "/decisions":
        _check_decision_body(s, org, body)


def _check_decision_body(s: Session, org: str, d: dict) -> None:
    ids = lambda v: [x for x in v if isinstance(x, str)] if isinstance(v, list) else []  # noqa: E731
    check_not_decider(s, org, [d.get("decider_id")] if isinstance(d.get("decider_id"), str) else [])
    check_not_decider(s, org, ids(d.get("approver_ids")), "approver")
    check_not_decider(s, org, ids(d.get("veto_ids")), "veto holder")


def agent_scope_allowed(scope: "AgentScope") -> bool:
    """An agent token of a guest's agent works only while the guest holds a live grant for the token's Extensyv."""
    from .. import tenancy
    from ..db import session_scope
    with tenancy.as_tenant(scope.org_id), session_scope() as s:
        if not is_guest_user(s, scope.org_id, scope.user_id):
            return True
        return live_grant(s, scope.extensyv_id, scope.user_id) is not None
