"""Ask about this card.

The person who received a card can ask the clerk what the record says before they act. The conversation belongs to
them alone (sealed), and the clerk cannot answer the card: there is no endpoint here that approves, objects or takes
over. A revised card is a different card, so it gets its own conversation.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from ..config import get_settings
from ..inquiry import service
from ..runtime import Runtime
from .deps import Auth, auth_context, rate_limit, runtime

router = APIRouter(prefix="/api/cards", tags=["inquiry"])


class AskIn(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


@router.get("/{card_id}/ask")
def conversation(card_id: str, auth: Auth = Depends(auth_context)):
    """What has already been asked about this card, and how much room is left."""
    return service.conversation(auth.org.id, auth.user.id, card_id)


@router.post("/{card_id}/ask")
async def ask(card_id: str, body: AskIn, request: Request, auth: Auth = Depends(auth_context),
              rt: Runtime = Depends(runtime)):
    """Ask the clerk one question. It reads the record and answers; it changes nothing."""
    await rate_limit(request, f"inquiry:{auth.user.id}", get_settings().rate_limit_inquiry_per_minute)
    return await service.ask(rt, auth.org.id, auth.user.id, card_id, body.message)


@router.delete("/{card_id}/ask")
def reset(card_id: str, auth: Auth = Depends(auth_context)):
    """Forget this conversation. The card and the record are untouched."""
    return service.reset(auth.org.id, auth.user.id, card_id)
