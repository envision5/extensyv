from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from ..db import get_session
from ..models import User
from ..runtime import Runtime
from ..schemas.api import CardResponseIn
from ..services import cards as svc
from ..services.errors import NotFound
from .deps import current_user, runtime

router = APIRouter(prefix="/api/cards", tags=["cards"])


@router.get("")
def inbox(status: str | None = Query(None, pattern="^(pending|answered|superseded)$"),
          user: User = Depends(current_user), s: Session = Depends(get_session)):
    return svc.inbox(s, user.id, status)


@router.get("/{card_id}")
def get_card(card_id: str, user: User = Depends(current_user), s: Session = Depends(get_session)):
    card = svc.get_card(s, card_id)
    if card.user_id != user.id:
        raise NotFound("Card not found")
    svc.mark_viewed(card_id, user.id)
    s.expire_all()
    return svc.view(s, svc.get_card(s, card_id))


@router.post("/{card_id}/respond")
async def respond(card_id: str, body: CardResponseIn, user: User = Depends(current_user),
                  rt: Runtime = Depends(runtime)):
    return await svc.respond(rt, card_id, user.id, body.response, body.option_id, body.note)