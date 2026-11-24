"""Request dependencies. Auth is a simple session: the caller names themselves in `X-User-Id`."""
from __future__ import annotations

from fastapi import Depends, Header, HTTPException
from sqlmodel import Session

from ..db import get_session
from ..models import User
from ..runtime import Runtime, get_runtime


def current_user(x_user_id: str | None = Header(default=None), s: Session = Depends(get_session)) -> User:
    if not x_user_id:
        raise HTTPException(401, "Send X-User-Id (pick a user first)")
    u = s.get(User, x_user_id)
    if not u:
        raise HTTPException(401, f"Unknown user {x_user_id}")
    return u


def runtime() -> Runtime:
    return get_runtime()