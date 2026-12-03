"""Flows: the follow-through after an Extensyv. Importing this package subscribes it to the domain events.
`decision_closed` (decided) and `outcome_approved` insert a `proposing` flow and return. The scheduler builds and runs it
(`engine.tick`). An action item finishing finishes the flow step it belongs to."""
from __future__ import annotations
from typing import Any
from ..measure import shadow
from ..services import hooks
from . import builtin, engine, kinds, templates
def _on_decision_closed(decision_id: str, outcome: str = "", **_: Any) -> None:
    if outcome == "decided" and not _shadow_decision(decision_id):  # a shadow Extensyv is never acted on
        engine.request_for_decision(decision_id)
def _on_outcome_approved(extensyv_id: str, **_: Any) -> None:
    if not shadow.is_shadow(extensyv_id):
        engine.request_for_outcome(extensyv_id)
def _shadow_decision(decision_id: str) -> bool:
    from ..db import session_scope
    from ..models import Decision
    from .. import tenancy
    with tenancy.as_tenant(None), session_scope() as s:
        d = s.get(Decision, decision_id)
    return d is None or shadow.is_shadow(d.extensyv_id)
hooks.subscribe("decision_closed", _on_decision_closed)
hooks.subscribe("outcome_approved", _on_outcome_approved)
hooks.subscribe("action_item_changed", engine.on_action_item_changed)
hooks.subscribe("followup_changed", builtin.on_followup_changed)
__all__ = ["builtin", "engine", "kinds", "templates"]
