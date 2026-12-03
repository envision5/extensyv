from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlmodel import Session

from ..db import get_session
from ..runtime import Runtime
from ..schemas.api import CardResponseIn
from ..services import cards as svc
from ..services.errors import NotFound
from .deps import Auth, auth_context, runtime

router = APIRouter(prefix="/api/cards", tags=["cards"])


def _in_org(s: Session, extensyv_id: str, auth: Auth) -> bool:
    from ..models import Extensyv
    from ..services import guests
    m = s.get(Extensyv, extensyv_id)
    allowed = guests.allowed_extensyvs(s, auth)
    return bool(m and m.org_id == auth.org.id and (allowed is None or extensyv_id in allowed))


@router.get("")
def inbox(status: str | None = Query(None, pattern="^(pending|answered|superseded)$"),
          auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    from ..services import guests
    user = auth.user
    allowed = guests.allowed_extensyvs(s, auth)  # a guest sees cards only for Extensyvs with a live grant
    return [c for c in svc.inbox(s, user.id, status) if c.get("org_id") == auth.org.id
            and (allowed is None or c.get("extensyv_id") in allowed)]


@router.get("/{card_id}")
def get_card(card_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    user = auth.user
    card = svc.get_card(s, card_id)
    if card.user_id != user.id or not _in_org(s, card.extensyv_id, auth):
        raise NotFound("Card not found")
    svc.mark_viewed(card_id, user.id)
    s.expire_all()
    return svc.view(s, svc.get_card(s, card_id))


@router.post("/{card_id}/respond")
async def respond(card_id: str, body: CardResponseIn, auth: Auth = Depends(auth_context),
                  rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    user = auth.user
    card = svc.get_card(s, card_id)
    if not _in_org(s, card.extensyv_id, auth):  # tenant boundary; who may answer is the authority layer's call
        raise NotFound("Card not found")
    return await svc.respond(rt, card_id, user.id, body.response, body.option_id, body.note)