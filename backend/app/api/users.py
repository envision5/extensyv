"""The organization directory, as seen by any member (used to pick invitees and deciders).
Guests are not part of the directory; a guest sees only the participants of the Extensyvs they were invited to."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlmodel import Session, select

from ..db import get_session
from ..models import Mandate, Membership, User
from .deps import Auth, auth_context

router = APIRouter(prefix="/api", tags=["users"])


@router.get("/users")
def list_users(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    q = select(User, Membership).where(Membership.org_id == auth.org.id, Membership.status == "active",
                                       Membership.user_id == User.id, User.status == "active")
    if auth.guest_extensyvs is not None:
        ids = set(s.exec(select(Mandate.user_id).where(Mandate.extensyv_id.in_(auth.guest_extensyvs))).all())
        q = q.where(User.id.in_(ids or {""}))
    else:
        q = q.where(Membership.role != "guest")
    rows = s.exec(q.order_by(User.name)).all()
    guest = auth.guest_extensyvs is not None  # external viewers do not get staff e-mail addresses
    return [{"id": u.id, "name": u.name, "title": u.title, "email": None if guest and u.id != auth.user.id else u.email,
             "roles": m.functional_roles, "guest": m.role == "guest"} for u, m in rows]
