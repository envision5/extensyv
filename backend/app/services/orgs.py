"""Organizations, members and the user lifecycle (invite, role changes, deactivation, erasure)."""
from __future__ import annotations

import re
from typing import Any

from sqlmodel import Session, select

from ..models import (
    ADMIN_ROLES,
    ORG_ROLES,
    Identity,
    Mandate,
    Membership,
    Organization,
    ScimGroup,
    User,
)
from ..util import iso, new_id, utcnow
from . import app_settings, audit, notify, sessions
from .errors import Conflict, Forbidden, Invalid, NotFound

ROLE_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,39}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def norm_email(email: str) -> str:
    e = email.strip().lower()
    if not EMAIL_RE.match(e) or len(e) > 254:
        raise Invalid("A valid e-mail address is required")
    return e


def norm_role(role: str) -> str:
    r = re.sub(r"[^a-z0-9_-]+", "-", role.strip().lower()).strip("-")
    if not ROLE_RE.match(r):
        raise Invalid(f"Invalid role name: {role!r}")
    return r


def slugify(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:60] or new_id()[:8]


# ----------------------------------------------------------------------------------------------- organizations
def create_org(s: Session, name: str, *, slug: str | None = None, external_id: str | None = None,
               settings: dict | None = None, org_id: str | None = None) -> Organization:
    slug = slugify(slug or name)
    if s.exec(select(Organization).where(Organization.slug == slug)).first():
        raise Conflict(f"Organization slug {slug!r} is taken")
    org = Organization(id=org_id or new_id(), name=name.strip(), slug=slug, external_id=external_id,
                       settings=settings or {})
    s.add(org)
    s.commit()
    return org


def get_org(s: Session, org_id: str) -> Organization:
    org = s.get(Organization, org_id)
    if not org:
        raise NotFound("Organization not found")
    return org


def org_out(org: Organization) -> dict[str, Any]:
    return {"id": org.id, "name": org.name, "slug": org.slug, "status": org.status,
            "external_id": org.external_id, "settings": org.settings, "created_at": iso(org.created_at)}


ALLOWED_SETTINGS = {"retention_days", "llm_monthly_call_budget", "jit_provisioning", "jit_default_role"} | app_settings.KEYS


def update_settings(s: Session, org: Organization, actor_id: str, changes: dict[str, Any]) -> Organization:
    unknown = set(changes) - ALLOWED_SETTINGS
    if unknown:
        raise Invalid(f"Unknown settings: {sorted(unknown)}")
    for key in ("retention_days", "llm_monthly_call_budget"):
        v = changes.get(key)
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v < 1):
            raise Invalid(f"{key} must be a positive integer or null")
    if "jit_default_role" in changes and changes["jit_default_role"] not in ("member", "auditor"):
        raise Invalid("jit_default_role must be member or auditor")
    tuned = app_settings.validate(changes)  # checked and cast; None puts a number back to the platform's value
    merged = {**org.settings, **{k: v for k, v in changes.items() if k not in tuned}, **{k: v for k, v in tuned.items() if v is not None}}
    for k, v in tuned.items():
        if v is None:
            merged.pop(k, None)
    org.settings = merged
    s.add(org)
    s.commit()
    audit.record(org.id, "org_settings_changed", actor_id, target_id=org.id, payload=changes)
    return org


# ----------------------------------------------------------------------------------------------- users
def get_user_by_email(s: Session, email: str) -> User | None:
    return s.exec(select(User).where(User.email == email.strip().lower())).first()


def ensure_user(s: Session, email: str, name: str = "", title: str = "", user_id: str | None = None) -> User:
    email = norm_email(email)
    u = get_user_by_email(s, email)
    if u:
        return u
    u = User(id=user_id or new_id(), email=email, name=(name or email.split("@")[0]).strip()[:120],
             title=title.strip()[:120])
    s.add(u)
    s.commit()
    return u


def user_out(u: User) -> dict[str, Any]:
    return {"id": u.id, "name": u.name, "title": u.title, "email": u.email, "status": u.status}


# ----------------------------------------------------------------------------------------------- memberships
def get_membership(s: Session, org_id: str, user_id: str) -> Membership | None:
    return s.exec(select(Membership).where(Membership.org_id == org_id, Membership.user_id == user_id)).first()


def require_member(s: Session, org_id: str, user_id: str) -> Membership:
    m = get_membership(s, org_id, user_id)
    if not m or m.status != "active":
        raise Invalid("That person is not an active member of this organization")
    return m


def functional_roles(s: Session, org_id: str, user_id: str) -> list[str]:
    m = get_membership(s, org_id, user_id)
    return list(m.functional_roles) if m and m.status == "active" else []


def role_holders(s: Session, org_id: str, role: str) -> list[User]:
    """The active members who hold a functional role. Used to name a sign-off blocker's owner."""
    rows = s.exec(select(Membership, User).where(Membership.org_id == org_id, Membership.status == "active",
                                                 Membership.user_id == User.id)).all()
    return [u for m, u in rows if role in (m.functional_roles or [])]


def active_memberships(s: Session, user_id: str) -> list[tuple[Membership, Organization]]:
    rows = s.exec(select(Membership, Organization).where(
        Membership.user_id == user_id, Membership.status == "active", Membership.org_id == Organization.id,
        Organization.status == "active")).all()
    return [(m, o) for m, o in rows]


def add_member(s: Session, org_id: str, user: User, *, role: str = "member", functional: list[str] | None = None,
               status: str = "active", source: str = "manual", invited_by: str | None = None) -> Membership:
    if role not in ORG_ROLES:
        raise Invalid(f"role must be one of {list(ORG_ROLES)}")
    if (role == "guest") != (source == "guest"):  # guest memberships come only from services/guests.py
        raise Invalid("Guest memberships are created by inviting a guest to a space")
    m = get_membership(s, org_id, user.id)
    if m:
        return m
    m = Membership(org_id=org_id, user_id=user.id, role=role,
                   functional_roles=sorted({norm_role(r) for r in functional or []}), status=status,
                   source=source, invited_by=invited_by)
    s.add(m)
    s.commit()
    return m


def member_out(m: Membership, u: User) -> dict[str, Any]:
    return {"user_id": u.id, "name": u.name, "title": u.title, "email": u.email, "user_status": u.status,
            "role": m.role, "functional_roles": m.functional_roles, "status": m.status, "source": m.source,
            "created_at": iso(m.created_at), "last_login_at": iso(u.last_login_at)}


def list_members(s: Session, org_id: str, include_inactive: bool = True) -> list[dict[str, Any]]:
    q = select(Membership, User).where(Membership.org_id == org_id, Membership.user_id == User.id)
    if not include_inactive:
        q = q.where(Membership.status == "active")
    return [member_out(m, u) for m, u in s.exec(q.order_by(User.name)).all()]


def _owners(s: Session, org_id: str) -> list[Membership]:
    return list(s.exec(select(Membership).where(Membership.org_id == org_id, Membership.role == "owner",
                                                Membership.status == "active")).all())


def _guard_admin_change(s: Session, actor: Membership, target: Membership, new_role: str | None) -> None:
    if actor.role not in ADMIN_ROLES:
        raise Forbidden("Only organization owners and admins can manage members")
    touches_owner = target.role == "owner" or new_role == "owner"
    if touches_owner and actor.role != "owner":
        raise Forbidden("Only an owner can change an owner or grant ownership")
    if target.role == "owner" and new_role not in (None, "owner"):
        if len(_owners(s, target.org_id)) <= 1:
            raise Conflict("An organization needs at least one active owner")


def invite_member(s: Session, actor: Membership, *, email: str, name: str = "", role: str = "member",
                  functional: list[str] | None = None, ip: str | None = None) -> Membership:
    if role == "guest":
        raise Invalid("Invite guests to a space, not to the organization")
    if role not in ORG_ROLES:
        raise Invalid(f"role must be one of {list(ORG_ROLES)}")
    if actor.role not in ADMIN_ROLES or (role == "owner" and actor.role != "owner"):
        raise Forbidden("You cannot invite with that role")
    user = ensure_user(s, email, name)
    if user.status == "erased":
        raise Conflict("That account was erased")
    existing = get_membership(s, actor.org_id, user.id)
    if existing and existing.role == "guest":
        raise Conflict("That person is a guest of this organization; guest access is managed per space")
    if existing and existing.status in ("active", "invited"):
        raise Conflict("That person is already a member or invited")
    if existing:  # previously deactivated: re-invite
        existing.status, existing.role = "invited", role
        existing.functional_roles = sorted({norm_role(r) for r in functional or []})
        existing.updated_at = utcnow()
        s.add(existing)
        s.commit()
        m = existing
    else:
        m = add_member(s, actor.org_id, user, role=role, functional=functional, status="invited", source="invite",
                       invited_by=actor.user_id)
    org = get_org(s, actor.org_id)
    inviter = s.get(User, actor.user_id)
    notify.org_invitation(org, user, inviter)
    audit.record(actor.org_id, "member_invited", actor.user_id, target_id=user.id,
                 payload={"role": role, "functional_roles": m.functional_roles}, ip=ip)
    return m


def update_member(s: Session, actor: Membership, user_id: str, *, role: str | None = None,
                  functional: list[str] | None = None, ip: str | None = None) -> Membership:
    target = get_membership(s, actor.org_id, user_id)
    if not target:
        raise NotFound("Member not found")
    if role is not None and role not in ORG_ROLES:
        raise Invalid(f"role must be one of {list(ORG_ROLES)}")
    if role == "guest" or (target.role == "guest" and role not in (None, "guest")):
        raise Conflict("Guest access is managed per space")
    _guard_admin_change(s, actor, target, role)
    before = {"role": target.role, "functional_roles": target.functional_roles}
    if role is not None:
        target.role = role
    if functional is not None:
        target.functional_roles = sorted({norm_role(r) for r in functional})
    target.updated_at = utcnow()
    s.add(target)
    s.commit()
    audit.record(actor.org_id, "member_updated", actor.user_id, target_id=user_id,
                 payload={"before": before, "after": {"role": target.role,
                                                      "functional_roles": target.functional_roles}}, ip=ip)
    return target


def set_member_status(s: Session, org_id: str, actor_id: str, user_id: str, status: str, *,
                      actor: Membership | None = None, ip: str | None = None, reason: str = "") -> Membership:
    """Deactivate or reactivate. Deactivation revokes the user's sessions in this organization at once."""
    target = get_membership(s, org_id, user_id)
    if not target:
        raise NotFound("Member not found")
    if actor is not None:
        if actor.user_id == user_id and status != "active":
            raise Conflict("You cannot deactivate yourself")
        _guard_admin_change(s, actor, target, None if status == "active" else "member")
    if target.status == status:
        return target
    target.status = status
    target.updated_at = utcnow()
    s.add(target)
    s.commit()
    if status != "active":
        sessions.revoke_user(s, user_id, org_id=org_id)
    audit.record(org_id, "member_deactivated" if status != "active" else "member_reactivated", actor_id,
                 target_id=user_id, payload={"reason": reason} if reason else {}, ip=ip)
    return target


def erase_user(s: Session, actor: Membership, user_id: str, ip: str | None = None) -> User:
    """Right to erasure. Anonymises the person; decision records keep their pseudonymous id."""
    if actor.role != "owner":
        raise Forbidden("Only an owner can erase a person")
    target = get_membership(s, actor.org_id, user_id)
    if not target:
        raise NotFound("Member not found")
    if user_id == actor.user_id:
        raise Conflict("You cannot erase yourself")
    others = [m for m, _ in active_memberships(s, user_id) if m.org_id != actor.org_id]
    if others:
        raise Conflict("This person belongs to other organizations; deactivate them here instead")
    user = s.get(User, user_id)
    sessions.revoke_user(s, user_id)
    for ident in s.exec(select(Identity).where(Identity.user_id == user_id)).all():
        s.delete(ident)
    from ..models import UserKey
    key = s.get(UserKey, user_id)
    if key:  # crypto-shredding: text this person sealed into ledgers becomes unrecoverable
        s.delete(key)
    from .. import tenancy
    from ..db import session_scope
    with tenancy.as_tenant(None), session_scope() as everywhere:  # the person's data in every organization
        for m in everywhere.exec(select(Mandate).where(Mandate.user_id == user_id)).all():
            m.preferences, m.rules, m.escalation_thresholds = {}, [], {}
            everywhere.add(m)
        from .privacy import scrub_user_text  # local import: privacy depends on this module
        scrub_user_text(everywhere, user_id)
        everywhere.commit()
    for g in s.exec(select(ScimGroup).where(ScimGroup.org_id == actor.org_id)).all():
        if user_id in g.member_ids:
            g.member_ids = [x for x in g.member_ids if x != user_id]
            s.add(g)
    user.name, user.title, user.email, user.status = "Erased user", "", None, "erased"
    target.status, target.functional_roles = "deactivated", []
    s.add(user)
    s.add(target)
    s.commit()
    from .. import crypto
    crypto.forget_user(user_id)
    audit.record(actor.org_id, "user_erased", actor.user_id, target_id=user_id, ip=ip)
    return user
