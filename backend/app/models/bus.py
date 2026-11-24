from __future__ import annotations

from sqlmodel import Field, SQLModel


class BusIdentity(SQLModel, table=True):
    """Credentials for the SwarmChat user that represents one actor."""

    bus_user: str = Field(primary_key=True)
    actor_id: str = Field(index=True)
    token: str