"""In-process domain events, so packages react to each other without importing each other.

Producers call `emit(name, **data)` after the change is committed; consumers `subscribe(name, fn)` at import time.
Handlers run synchronously and must be fast and never raise (failures are logged and contained). Slow work, such as
calling an external API, belongs in a queued job the handler creates.

Events in use:
  action_item_changed   item_id, change ("created" | "updated" | "deleted")
  meenoe_created        meenoe_id
  meenoe_closed         meenoe_id
  decision_closed       decision_id, outcome ("decided" | "failed")
  card_created          card_id, decision_id, user_id
  checkin_created       checkin_id, user_id
  live_meeting_requested meenoe_id, decision_id (None for conversation_prep), reason, suggested_minutes,
                        attendee_ids, agenda (list of str)
  outcome_ready         meenoe_id, outcome_id, kind (shortlist | digest | ranking | alignment | retro | agenda)
"""
from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from typing import Any

log = logging.getLogger("meenoe.hooks")
_handlers: dict[str, list[Callable[..., Any]]] = defaultdict(list)


def subscribe(name: str, fn: Callable[..., Any]) -> Callable[..., Any]:
    if fn not in _handlers[name]:
        _handlers[name].append(fn)
    return fn


def emit(name: str, **data: Any) -> None:
    for fn in list(_handlers.get(name, ())):
        try:
            fn(**data)
        except Exception:  # noqa: BLE001 - one consumer's failure never breaks the producer
            log.exception("hook %s handler %s failed", name, getattr(fn, "__name__", fn))
