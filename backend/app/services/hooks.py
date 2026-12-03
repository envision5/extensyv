"""In-process domain events, so packages react to each other without importing each other.

Producers call `emit(name, **data)` after the change is committed; consumers `subscribe(name, fn)` at import time.
Handlers run synchronously and must be fast and never raise (failures are logged and contained). Slow work, such as
calling an external API, belongs in a queued job the handler creates.

Events in use:
  action_item_changed   item_id, change ("created" | "updated" | "deleted")
  extensyv_created        extensyv_id
  extensyv_closed         extensyv_id
  decision_closed       decision_id, outcome ("decided" | "failed")
  card_created          card_id, decision_id, user_id
  checkin_created       checkin_id, user_id
  live_meeting_requested extensyv_id, decision_id (None for conversation_prep), reason, suggested_minutes,
                        attendee_ids, agenda (list of str)
  outcome_ready         extensyv_id, outcome_id, kind (shortlist | digest | ranking | alignment | retro | agenda)
  outcome_approved      extensyv_id, outcome_id, kind (same kinds), after the approval is ledgered
  flow_proposed         flow_id (a follow-through flow waits for the owner or decider)
  flow_accepted         flow_id
  flow_blocked          flow_id (a step failed or was cancelled)
  flow_completed        flow_id
  flow_step_awaiting    step_id, user_id (a person has a task, approval or check)
  flow_step_held        step_id (a reserved step waits for a person to do it or approve it)
  flow_step_overdue     step_id
  followup_changed      kind ("poll" | "course" | "signature"), entity_id, extensyv_id, flow_step_id (None unless a flow step owns it);
                        a poll, a course or a signature request changed. The flow engine finishes the step it belongs to, and a
                        learning Extensyv rebuilds its outcome.
"""
from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from typing import Any

log = logging.getLogger("extensyv.hooks")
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
