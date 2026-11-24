from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import Session, select

from ..db import get_session
from ..models import User
from ..schemas.api import UserCreate
from .deps import current_user

router = APIRouter(prefix="/api", tags=["users"])


def user_out(u: User) -> dict:
    return {"id": u.id, "name": u.name, "title": u.title, "roles": u.roles}


@router.get("/users")
def list_users(s: Session = Depends(get_session)):
    return [user_out(u) for u in s.exec(select(User).order_by(User.name)).all()]


@router.post("/users", status_code=201)
def create_user(body: UserCreate, s: Session = Depends(get_session)):
    """Simple-session prototype: anyone can add a person. (Real auth is out of scope for v0.1.)"""
    if s.get(User, body.id):
        raise HTTPException(409, f"User {body.id} already exists")
    u = User(id=body.id, name=body.name, title=body.title, roles=body.roles)
    s.add(u)
    s.commit()
    return user_out(u)


@router.get("/me")
def me(user: User = Depends(current_user)):
    return user_out(user)