"""Card inquiries: the conversation a person has with Extensyv's clerk before they answer a card.

The clerk reads the record (the card as shown, the discussion, the ledger, the documents, the person's own mandate)
and answers questions about it. It never acts: nothing here can approve, object, take over or write to the ledger.

What the person asks and what they are told is theirs alone. The transcript is sealed with their own key
(crypto.seal), like prep, so erasing the person shreds it and nobody else - not the owner, not an auditor - can read
it. Only counts sit in the clear.
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, Column, UniqueConstraint
from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field


def _sealed():  # noqa: ANN202
    return Field(default=None, sa_column=Column(JSON, nullable=True))


class CardInquiry(SQLModel, table=True):
    """One conversation per (card, person). A revised card is a new card, so it starts a new conversation."""

    __tablename__ = "card_inquiries"
    __table_args__ = (UniqueConstraint("card_id", "user_id", name="uq_card_inquiry_card_user"),)

    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    card_id: str = Field(index=True)
    decision_id: str = Field(index=True)
    user_id: str = Field(index=True)
    turn_count: int = 0
    transcript_sealed: dict | str | None = _sealed()  # crypto.seal(user_id, json list of turns)
    created_at: datetime = created_field()
    updated_at: datetime = created_field()


__all__ = ["CardInquiry"]
