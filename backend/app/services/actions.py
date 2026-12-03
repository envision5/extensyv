"""Action items: create and change them here so every change is ledgered, announced and synced.

Formats, agents, humans and integrations all go through these functions. Each change emits the
`action_item_changed` hook (integrations mirror it to Jira/Linear/Asana) and a live `action_item_updated` event.
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlmodel import Session

from ..events import hub
from ..models import ACTION_STATUSES, ActionItem, Extensyv
from ..util import iso, to_utc, utcnow
from . import hooks, ledger
from .errors import Invalid, NotFound


def out(item: ActionItem, names: dict[str, str] | None = None) -> dict[str, Any]:
    names = names or {}
    return {"id": item.id, "extensyv_id": item.extensyv_id, "decision_id": item.decision_id, "title": item.title,
            "detail": item.detail, "owner_id": item.owner_id, "owner_name": names.get(item.owner_id or ""),
            "due_date": iso(item.due_date), "status": item.status, "source": item.source,
            "proposed": bool(item.meta.get("proposed")), "created_by": item.created_by,
            "created_at": iso(item.created_at), "updated_at": iso(item.updated_at),
            "completed_at": iso(item.completed_at), "external_system": item.external_system,
            "external_url": item.external_url, "sync_status": item.sync_status}


def _changed(item: ActionItem, change: str, actor_id: str, payload: dict) -> None:
    ledger.record(item.extensyv_id, f"action_item_{change}", actor_id, {"action_item_id": item.id, **payload},
                  item.decision_id)
    hub.publish({"type": "action_item_updated", "action_item_id": item.id}, item.extensyv_id)
    hooks.emit("action_item_changed", item_id=item.id, change=change)


def create(s: Session, *, extensyv_id: str, title: str, created_by: str, detail: str = "", owner_id: str | None = None,
           due_date: datetime | None = None, decision_id: str | None = None, source: str = "human",
           proposed: bool = False, meta: dict | None = None) -> ActionItem:
    """Create an item. `proposed` items (usually from agents) wait for a human to accept them."""
    extensyv = s.get(Extensyv, extensyv_id)
    if extensyv is None:
        raise NotFound("Extensyv not found")
    title = title.strip()
    if not title:
        raise Invalid("An action item needs a title")
    item = ActionItem(org_id=extensyv.org_id, extensyv_id=extensyv_id, decision_id=decision_id, title=title[:300],
                      detail=detail.strip()[:4000], owner_id=owner_id,
                      due_date=to_utc(due_date) if due_date else None, source=source, created_by=created_by,
                      meta={**(meta or {}), **({"proposed": True} if proposed else {})})
    s.add(item)
    s.commit()
    _changed(item, "created", created_by, {"title": item.title, "owner_id": owner_id, "due_date": iso(item.due_date),
                                           "proposed": proposed})
    return item


def update(s: Session, item_id: str, actor_id: str, **changes: Any) -> ActionItem:
    """Change title, detail, owner_id, due_date, status, or accept a proposal (`proposed=False`)."""
    item = s.get(ActionItem, item_id)
    if item is None:
        raise NotFound("Action item not found")
    applied: dict[str, Any] = {}
    for key in ("title", "detail", "owner_id", "due_date", "status", "proposed"):
        if key not in changes:
            continue
        value = changes[key]
        if key == "status":
            if value not in ACTION_STATUSES:
                raise Invalid(f"status must be one of {list(ACTION_STATUSES)}")
            item.completed_at = utcnow() if value == "done" else None
        if key == "proposed":
            item.meta = {k: v for k, v in item.meta.items() if k != "proposed"} if not value else \
                {**item.meta, "proposed": True}
        elif key == "due_date":
            item.due_date = to_utc(value) if value else None
        else:
            setattr(item, key, value)
        applied[key] = iso(value) if isinstance(value, datetime) else value
    item.updated_at = utcnow()
    s.add(item)
    s.commit()
    if applied:
        _changed(item, "updated", actor_id, applied)
    return item


def set_external(s: Session, item_id: str, *, system: str, external_id: str | None, url: str | None,
                 status: str) -> None:
    """Integrations record where an item is mirrored. Does not emit `action_item_changed` (no sync loop)."""
    item = s.get(ActionItem, item_id)
    if item is None:
        return
    item.external_system, item.external_id, item.external_url, item.sync_status = system, external_id, url, status
    s.add(item)
    s.commit()
    hub.publish({"type": "action_item_updated", "action_item_id": item.id}, item.extensyv_id)
