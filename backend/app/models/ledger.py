from __future__ import annotations

from datetime import datetime

from sqlalchemy import event
from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field


class LedgerEvent(SQLModel, table=True):
    """Append-only. Each row hashes its predecessor, so edits and deletions are detectable."""

    id: str = Field(default_factory=new_id, primary_key=True)
    seq: int | None = Field(default=None, index=True)  # allocated from the database sequence (db.allocate_seq)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    decision_id: str | None = Field(default=None, index=True)
    event_type: str = Field(index=True)
    actor_id: str
    payload: dict = json_field(dict)
    created_at: datetime = created_field()
    prev_hash: str = ""
    hash: str = ""


class ChainHead(SQLModel, table=True):
    """The recorded length and head hash of one hash chain ("ledger:<extensyv_id>" or "audit:<org_id>"), kept with a
    keyed MAC. Without it a chain with its newest rows deleted is still internally consistent. Rewritten on every
    append, in the same transaction, so unlike the events it is not append-only."""
    __tablename__ = "chain_heads"
    chain_key: str = Field(primary_key=True)
    org_id: str = Field(index=True)
    length: int = 0
    head_hash: str = ""
    mac: str = ""
    updated_at: datetime = created_field()


@event.listens_for(LedgerEvent, "before_update")
def _no_update(*_):  # noqa: ANN002
    raise RuntimeError("The ledger is append-only: events cannot be updated.")


@event.listens_for(LedgerEvent, "before_delete")
def _no_delete(*_):  # noqa: ANN002
    raise RuntimeError("The ledger is append-only: events cannot be deleted.")