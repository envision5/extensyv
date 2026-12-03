"""Turn a verified identity into an Extensyv user with an active organization."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, select

from ..models import Identity, Membership, Organization, User
from ..services import orgs
from ..util import new_id, utcnow


class LoginDenied(Exception):
    def __init__(self, reason: str, user_id: str | None = None):
        super().__init__(reason)
        self.reason, self.user_id = reason, user_id


@dataclass
class LoginResult:
    user: User
    org_id: str
    activated: list[str]  # org ids whose invitation this login accepted
    provisioned: list[str]  # org ids joined just in time


def _accept_invitations(s: Session, user: User) -> list[str]:
    out = []
    for m in s.exec(select(Membership).where(Membership.user_id == user.id, Membership.status == "invited")).all():
        m.status, m.updated_at = "active", utcnow()
        s.add(m)
        out.append(m.org_id)
    s.commit()
    return out


def _jit(s: Session, user: User, aliases: list[str]) -> tuple[list[str], str | None]:
    """Join organizations named in the token whose settings allow just-in-time provisioning."""
    joined, preferred = [], None
    for alias in aliases:
        org = s.exec(select(Organization).where(Organization.external_id == alias)).first()
        if not org or org.status != "active":
            continue
        preferred = preferred or org.id
        m = orgs.get_membership(s, org.id, user.id)
        if m is None and org.settings.get("jit_provisioning"):
            orgs.add_member(s, org.id, user, role=org.settings.get("jit_default_role", "member"), source="jit")
            joined.append(org.id)
    return joined, preferred


def finish(s: Session, user: User, aliases: list[str] | None = None) -> LoginResult:
    if user.status != "active":
        raise LoginDenied("This account is disabled", user.id)
    activated = _accept_invitations(s, user)
    provisioned, preferred = _jit(s, user, aliases or [])
    active = orgs.active_memberships(s, user.id)
    if not active:
        raise LoginDenied("Your account is not a member of any organization on Extensyv yet. "
                          "Ask your administrator for an invitation.", user.id)
    ids = [m.org_id for m, _ in active]
    org_id = preferred if preferred in ids else ids[0]
    user.last_login_at = utcnow()
    s.add(user)
    s.commit()
    return LoginResult(user, org_id, activated, provisioned)


def from_oidc(s: Session, issuer: str, claims: dict[str, Any], *, require_verified_email: bool,
              aliases: list[str]) -> LoginResult:
    sub = str(claims["sub"])
    email = (claims.get("email") or claims.get("preferred_username") or "").strip().lower()
    verified = bool(claims.get("email_verified")) or not require_verified_email
    name = claims.get("name") or " ".join(x for x in (claims.get("given_name"), claims.get("family_name")) if x)

    ident = s.exec(select(Identity).where(Identity.issuer == issuer, Identity.subject == sub)).first()
    user = s.get(User, ident.user_id) if ident else None
    if user is None:
        if not email or "@" not in email:
            raise LoginDenied("Your identity provider did not send an e-mail address")
        if not verified:
            raise LoginDenied("Your e-mail address is not verified at your identity provider")
        user = orgs.get_user_by_email(s, email)
        if user is None:
            user = User(id=new_id(), email=email, name=(name or email.split("@")[0])[:120])
            s.add(user)
            s.commit()
        ident = Identity(user_id=user.id, issuer=issuer, subject=sub)
    elif name and user.name != name and user.status == "active":
        user.name = name[:120]
        s.add(user)
    ident.last_used_at = utcnow()
    s.add(ident)
    s.commit()
    return finish(s, user, aliases)
