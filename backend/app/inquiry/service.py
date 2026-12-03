"""Card inquiries: the conversation a person has with the clerk about one card.

The conversation is private to that person (sealed, like prep) and read-only against the record: nothing here
answers the card. It survives a reload and a revised card gets its own conversation, because the revised card is a
different card.
"""
from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING, Any

from sqlmodel import select

from .. import crypto, tenancy
from ..db import session_scope
from ..llm import metering
from ..models import Card, CardInquiry, Extensyv
from ..util import iso, utcnow
from . import agent as clerk
from .record import AskScope, RecordError

if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime

log = logging.getLogger("extensyv.inquiry")
MAX_TURNS = 40  # questions per card; the transcript keeps both sides of each
MAX_MESSAGE = 2000
TRANSCRIPT_KEEP = MAX_TURNS * 2


def _seal(user_id: str, turns: list[dict[str, Any]]) -> Any:
    return crypto.seal(user_id, json.dumps(turns, default=str, separators=(",", ":")))


def _unseal(row: CardInquiry | None) -> list[dict[str, Any]]:
    if row is None or not row.transcript_sealed:
        return []
    raw = crypto.open_sealed(row.transcript_sealed)
    if not isinstance(raw, str):
        return []  # erased: the key is gone and so is the conversation
    try:
        turns = json.loads(raw)
    except json.JSONDecodeError:
        return []
    return [t for t in turns if isinstance(t, dict) and t.get("role") in ("you", "clerk")]


def _row(s, card_id: str, user_id: str) -> CardInquiry | None:  # noqa: ANN001
    return s.exec(select(CardInquiry).where(CardInquiry.card_id == card_id,
                                            CardInquiry.user_id == user_id)).first()


def _scope(s, card_id: str, user_id: str, org_id: str) -> AskScope:  # noqa: ANN001
    """The card must be this person's, in this organization. Anything else is a 404, not a hint."""
    from ..services.errors import NotFound

    card = s.get(Card, card_id)
    extensyv = s.get(Extensyv, card.extensyv_id) if card else None
    if card is None or extensyv is None or card.user_id != user_id or extensyv.org_id != org_id:
        raise NotFound("Card not found")
    return AskScope(org_id=org_id, extensyv_id=card.extensyv_id, decision_id=card.decision_id,
                    card_id=card.id, user_id=user_id)


def conversation(org_id: str, user_id: str, card_id: str) -> dict[str, Any]:
    with tenancy.as_tenant(org_id), session_scope() as s:
        scope = _scope(s, card_id, user_id, org_id)
        row = _row(s, scope.card_id, user_id)
        turns = _unseal(row)
    return {"card_id": card_id, "messages": turns, "turn_count": len([t for t in turns if t["role"] == "you"]),
            "max_turns": MAX_TURNS}


def reset(org_id: str, user_id: str, card_id: str) -> dict[str, Any]:
    with tenancy.as_tenant(org_id), session_scope() as s:
        scope = _scope(s, card_id, user_id, org_id)
        row = _row(s, scope.card_id, user_id)
        if row is not None:
            s.delete(row)
            s.commit()
    return {"card_id": card_id, "messages": [], "turn_count": 0, "max_turns": MAX_TURNS}


async def ask(rt: Runtime, org_id: str, user_id: str, card_id: str, message: str) -> dict[str, Any]:
    """One question, one answer. The question is stored even if the clerk fails, so nothing is lost silently."""
    from ..services.errors import Conflict, Invalid

    message = (message or "").strip()
    if not message:
        raise Invalid("Ask something first")
    if len(message) > MAX_MESSAGE:
        raise Invalid(f"That question is longer than {MAX_MESSAGE} characters")
    with tenancy.as_tenant(org_id), session_scope() as s:
        scope = _scope(s, card_id, user_id, org_id)
        row = _row(s, scope.card_id, user_id)
        turns = _unseal(row)
        asked = len([t for t in turns if t["role"] == "you"])
        if asked >= MAX_TURNS:
            raise Conflict("This conversation is full; clear it to start again")
    try:
        metering.check_budget(org_id, clerk.STATION)
    except Exception as e:  # noqa: BLE001 - over budget is a "not now", not a server fault
        raise Conflict("This organization's model budget is used up for this month") from e
    history = turns[-clerk.HISTORY_TURNS * 2:]
    with metering.for_org(org_id):
        try:
            result = await clerk.answer(rt, scope, message, history)
        except RecordError as e:
            raise Invalid(str(e)) from e
        except Exception as e:  # noqa: BLE001 - the person gets the reason, never a stack trace
            log.exception("card inquiry failed")
            raise Conflict("The clerk could not read the record just now. Try again.") from e
    now = iso(utcnow())
    turns = turns + [
        {"role": "you", "text": message, "at": now},
        {"role": "clerk", "text": result.text, "at": now, "citations": result.citations,
         "read": [r.out() for r in result.reads], "engine": result.engine},
    ]
    with tenancy.as_tenant(org_id), session_scope() as s:
        row = _row(s, scope.card_id, user_id)
        if row is None:
            row = CardInquiry(org_id=org_id, extensyv_id=scope.extensyv_id, card_id=scope.card_id,
                              decision_id=scope.decision_id, user_id=user_id)
        row.transcript_sealed = _seal(user_id, turns[-TRANSCRIPT_KEEP:])
        row.turn_count = len([t for t in turns if t["role"] == "you"])
        row.updated_at = utcnow()
        s.add(row)
        s.commit()
        saved = _unseal(row)
    return {"card_id": card_id, "messages": saved, "turn_count": len([t for t in saved if t["role"] == "you"]),
            "max_turns": MAX_TURNS, "engine": result.engine, "seconds": result.seconds}
