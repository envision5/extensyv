"""MCP tools contributed by the formats workstream. `register(server, as_text)` adds them to the advocate tool server.
Scoped like every tool by the agent token (`mcp_tools._scope()`): the Extensyv and principal it was minted for.
`propose_action_item` is the only tool that writes, and what it writes is a PROPOSAL a human must accept."""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlmodel import select

from .. import tenancy
from ..db import session_scope
from ..models import ActionItem, Decision, FormatEntry, Mandate, Extensyv, User
from ..util import utcnow
from .mcp_tools import ToolError, _scope

MAX_PROPOSALS = 20  # per agent per Extensyv


def _extensyv(s, scope) -> Extensyv:  # noqa: ANN001
    m = s.get(Extensyv, scope.extensyv_id)
    member = s.exec(select(Mandate.id).where(Mandate.extensyv_id == scope.extensyv_id,
                                             Mandate.user_id == scope.user_id)).first() if m else None
    if not m or m.org_id != scope.org_id or member is None:
        raise ToolError("extensyv not found")
    return m


def propose_action_item(title: str, detail: str = "", owner_name: str | None = None,
                        due_in_days: int | None = None) -> dict[str, Any]:
    from ..services import actions
    scope = _scope()
    title = (title or "").strip()
    if not title:
        raise ToolError("title is required")
    if due_in_days is not None and not 0 <= int(due_in_days) <= 365:
        raise ToolError("due_in_days must be between 0 and 365")
    actor = f"agent:{scope.user_id}"
    with tenancy.as_tenant(scope.org_id), session_scope() as s:
        m = _extensyv(s, scope)
        mine = s.exec(select(ActionItem.id).where(ActionItem.extensyv_id == m.id, ActionItem.created_by == actor)).all()
        if len(mine) >= MAX_PROPOSALS:
            raise ToolError(f"you already proposed {MAX_PROPOSALS} action items in this Extensyv")
        owner_id = None
        if owner_name:
            ids = list(s.exec(select(Mandate.user_id).where(Mandate.extensyv_id == m.id)).all())
            wanted = owner_name.strip().lower()
            for u in s.exec(select(User).where(User.id.in_(ids))).all():
                if wanted in (u.id.lower(), u.name.lower(), u.name.lower().split()[0]):
                    owner_id = u.id
                    break
            if owner_id is None:
                raise ToolError(f"{owner_name} is not a participant of this Extensyv")
        d = s.get(Decision, scope.decision_id)
        item = actions.create(s, extensyv_id=m.id, title=title[:300], created_by=actor, detail=detail or "",
                              owner_id=owner_id, due_date=utcnow() + timedelta(days=int(due_in_days))
                              if due_in_days is not None else None,
                              decision_id=d.id if d and d.extensyv_id == m.id else None, source="agent", proposed=True)
        return {"proposed": True, "action_item_id": item.id, "title": item.title, "owner_id": owner_id,
                "note": "A human must accept this proposal before it becomes an action item."}


def format_context() -> dict[str, Any]:
    scope = _scope()
    with tenancy.as_tenant(scope.org_id), session_scope() as s:
        m = _extensyv(s, scope)
        rows = s.exec(select(FormatEntry).where(FormatEntry.extensyv_id == m.id).order_by(FormatEntry.created_at)).all()
        visible = [e for e in rows if e.visibility == "public" or (e.visibility == "private"
                                                                   and e.user_id == scope.user_id)]
        return {"extensyv": {"title": m.title, "objective": m.objective, "format": m.format, "effort": m.effort},
                "inputs": m.format_config,
                "contributions": [{"user_id": e.user_id, "kind": e.kind, "round": e.round, "content": e.content,
                                   "private": e.visibility == "private"} for e in visible[-80:]]}


def register(server, as_text) -> None:  # noqa: ANN001
    @server.tool(name="propose_action_item", description=(
        "Propose a follow-up action item for this Extensyv (title, detail, optional owner by name, optional due in "
        "N days). It is only a proposal: a human accepts or edits it. Do not propose duplicates."))
    def propose_action_item_tool(title: str, detail: str = "", owner_name: str | None = None,
                                 due_in_days: int | None = None) -> str:
        return as_text(propose_action_item, title, detail, owner_name, due_in_days)

    @server.tool(name="get_format_context", description=(
        "The meeting format you are working in (brainstorm, status, prioritization, alignment, retro, conversation "
        "prep): its inputs and the contributions so far (yours, including private ones, and everyone's public ones)."))
    def get_format_context() -> str:
        return as_text(format_context)
