"""The organization directory, as seen by any member (used to pick invitees and deciders)."""
from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlmodel import Session, select

from ..db import get_session
from ..models import Membership, User
from .deps import Auth, auth_context

router = APIRouter(prefix="/api", tags=["users"])


@router.get("/users")
def list_users(auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    rows = s.exec(select(User, Membership).where(Membership.org_id == auth.org.id, Membership.status == "active",
                                                 Membership.user_id == User.id, User.status == "active")
                  .order_by(User.name)).all()
    return [{"id": u.id, "name": u.name, "title": u.title, "email": u.email, "roles": m.functional_roles}
            for u, m in rows]
