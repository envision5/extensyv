"""Action items: the follow-through every meeting format produces. Shared by formats, integrations and the UI."""
from __future__ import annotations

from datetime import datetime

from sqlmodel import Field, SQLModel

from ..util import new_id
from .base import created_field, json_field, optional_dt

ACTION_STATUSES = ("open", "in_progress", "done", "cancelled")


class ActionItem(SQLModel, table=True):
    __tablename__ = "action_items"

    id: str = Field(default_factory=new_id, primary_key=True)
    org_id: str = Field(index=True)
    extensyv_id: str = Field(index=True)
    decision_id: str | None = Field(default=None, index=True)
    title: str
    detail: str = ""
    owner_id: str | None = Field(default=None, index=True)  # a member (or guest) of the organization
    due_date: datetime | None = optional_dt()
    status: str = Field(default="open", index=True)  # open | in_progress | done | cancelled
    source: str = "human"  # human | agent | format
    created_by: str
    created_at: datetime = created_field()
    updated_at: datetime = created_field()
    completed_at: datetime | None = optional_dt()
    # set by app/integrations when the item is mirrored into Jira, Linear or Asana
    external_system: str | None = None
    external_id: str | None = None
    external_url: str | None = None
    sync_status: str | None = None  # pending | synced | failed
    meta: dict = json_field(dict)


__all__ = ["ACTION_STATUSES", "ActionItem"]
