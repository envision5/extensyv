"""Column helpers shared by the table models."""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Column, DateTime
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field

from ..util import utcnow


class UTCDateTime(TypeDecorator):
    """Stores naive UTC, always returns timezone-aware UTC."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):  # noqa: ANN001
        if value is None:
            return None
        if value.tzinfo is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).replace(tzinfo=None)

    def process_result_value(self, value, dialect):  # noqa: ANN001
        return value.replace(tzinfo=timezone.utc) if value is not None else None


def dt_now() -> datetime:  # pragma: no cover - trivial
    return utcnow()


def created_field():
    return Field(default_factory=utcnow, sa_column=Column(UTCDateTime, nullable=False))


def required_dt():
    return Field(sa_column=Column(UTCDateTime, nullable=False))


def optional_dt():
    return Field(default=None, sa_column=Column(UTCDateTime, nullable=True))


def json_field(factory):  # noqa: ANN001
    return Field(default_factory=factory, sa_column=Column(JSON, nullable=False))
