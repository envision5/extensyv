from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from .base import created_field, optional_dt


class User(SQLModel, table=True):
    """A human. Every user also has one advocate agent, `agent:<user id>`.

    The id is an opaque identifier (a UUID for real users) so that ledger rows stay pseudonymous: names and
    e-mail addresses live only here and are resolved at read time. Organization roles live on Membership.
    """
    __tablename__ = "users"

    id: str = Field(primary_key=True)
    email: str | None = Field(default=None, index=True, unique=True)  # lower-cased; None once erased
    name: str
    title: str = ""
    status: str = "active"  # active | deactivated | erased
    created_at: datetime = created_field()
    last_login_at: datetime | None = optional_dt()
