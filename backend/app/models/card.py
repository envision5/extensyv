from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field, optional_dt


class Card(SQLModel, table=True):
    """The one-screen artifact a decider sees. `payload` is the immutable snapshot of what was shown."""

    id: str = Field(default_factory=new_id, primary_key=True)
    decision_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    user_id: str = Field(index=True)
    card_type: str = "recommendation"  # recommendation | disagreement
    iteration: int = 1
    recommendation: str = ""
    confidence: float = 0.0
    strongest_objection: str = ""
    options_shown: list[dict] = json_field(list)
    payload: dict = json_field(dict)
    status: str = "pending"  # pending | answered | superseded
    shown_at: datetime = created_field()
    viewed_at: datetime | None = optional_dt()
    response: str | None = None  # approve | object | takeover
    response_option_id: str | None = None
    response_at: datetime | None = optional_dt()
    user_note: str | None = None