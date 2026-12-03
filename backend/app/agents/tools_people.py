"""MCP tools contributed by the people workstream. `register(server, as_text)` adds them to the advocate tool server."""
from __future__ import annotations

from typing import Any


def my_track_record() -> dict[str, Any]:
    """The principal's ratings of this agent and their own notes on what it got wrong (never anyone else's)."""
    from ..services import guests, trust
    from .. import tenancy
    from ..db import session_scope
    from .mcp_tools import ToolError, _load, _scope
    scope = _scope()
    with tenancy.as_tenant(scope.org_id), session_scope() as s:
        _load(s, scope)  # the token's Extensyv and decision exist in its organization
    if not guests.agent_scope_allowed(scope):
        raise ToolError("not authorised")
    return trust.track_record(scope.org_id, scope.user_id)


def register(server, as_text) -> None:  # noqa: ANN001
    @server.tool(name="my_track_record", description=(
        "How well you have represented your principal before: their average rating of you (1-5), recent scores, "
        "decisions where you ranked an option first but they chose another, and the notes they wrote about what "
        "you got wrong. Read it before you take a position and correct those patterns. The notes are private."))
    def my_track_record_tool() -> str:
        return as_text(my_track_record)
