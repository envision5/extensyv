from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from ..util import new_id  # noqa: F401
from .base import created_field, json_field


class User(SQLModel, table=True):
    """A human. Every user also has one advocate agent, `agent:<user id>`."""

    __tablename__ = "users"

    id: str = Field(primary_key=True)
    name: str
    title: str = ""
    roles: list[str] = json_field(list)  # e.g. ["legal"]; used by required_signoff constraints
    created_at: datetime = created_field()