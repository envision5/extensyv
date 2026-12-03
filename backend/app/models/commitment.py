from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field


class Commitment(SQLModel, table=True):
    id: str = Field(default_factory=new_id, primary_key=True)
    extensyv_id: str = Field(index=True)
    decision_id: str = Field(index=True)
    option_id: str
    summary: str
    committed_by: str
    terms: dict = json_field(dict)
    card_id: str | None = None
    created_at: datetime = created_field()


class Signoff(SQLModel, table=True):
    """A human sign-off in a named role (e.g. legal), required by `required_signoff` constraints."""

    id: str = Field(default_factory=new_id, primary_key=True)
    extensyv_id: str = Field(index=True)
    decision_id: str = Field(index=True)
    role: str
    user_id: str
    note: str = ""
    created_at: datetime = created_field()