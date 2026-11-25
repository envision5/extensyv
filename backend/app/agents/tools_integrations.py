"""MCP tools contributed by the integrations workstream. `register(server, as_text)` adds them to the advocate tool server."""
from __future__ import annotations

import json
from typing import Any

from sqlmodel import select

from .. import tenancy
from ..db import session_scope
from ..models import Membership, User
from ..util import iso


def _resolve(s, org_id: str, names: list[str]) -> tuple[list[User], list[str]]:  # noqa: ANN001
    members = s.exec(select(User).where(Membership.org_id == org_id, Membership.user_id == User.id,
                                        Membership.status == "active", User.status == "active")).all()
    found, unresolved = [], []
    for raw in names[:20]:
        n = (raw or "").strip().lower()
        if not n:
            continue
        exact = [u for u in members if u.name.lower() == n or (u.email or "").lower() == n]
        partial = exact or [u for u in members if n in u.name.lower().split() or u.name.lower().startswith(n)]
        if len(partial) == 1:
            found.append(partial[0])
        else:
            unresolved.append(raw if not partial else f"{raw} (ambiguous: {', '.join(u.name for u in partial[:5])})")
    return list({u.id: u for u in found}.values()), unresolved


async def find_meeting_slot(attendee_names: list[str], minutes: int = 30) -> dict[str, Any]:
    """Read-only: free slots for named colleagues in the next three working days, via the organization's calendar."""
    from ..integrations import calendar
    from ..integrations.http import NotConnected, ProviderError
    from .mcp_tools import ToolError, _scope
    scope = _scope()
    minutes = max(15, min(int(minutes or 30), 180))
    with tenancy.as_tenant(scope.org_id), session_scope() as s:
        principal = s.get(User, scope.user_id)
        users, unresolved = _resolve(s, scope.org_id, list(attendee_names or []))
        if principal and principal.id not in {u.id for u in users}:
            users.append(principal)
        try:
            from ..integrations import connections
            from ..models import ORG_OWNER
            row = connections.org_settings(s, scope.org_id)
            order = [row.calendar_provider] if row.calendar_provider else ["google", "microsoft"]
            conn = next((c for c in (connections.active(s, scope.org_id, p, ORG_OWNER) for p in order) if c), None)
            if conn is None:
                raise NotConnected("no organization calendar")
        except NotConnected as e:
            raise ToolError("the organization has no calendar connection") from e
        conn_id, provider, tz = conn.id, conn.provider, row.timezone
    emails = sorted({u.email for u in users if u.email})
    try:
        slots = await calendar.availability(conn_id, provider, emails, minutes, tz, count=3)
    except (NotConnected, ProviderError) as e:
        raise ToolError(f"calendar unavailable: {e}") from e
    return {"attendees": [u.name for u in users], "unresolved": unresolved, "minutes": minutes, "timezone": tz,
            "slots": [{"start": iso(a), "end": iso(b)} for a, b in slots],
            "note": "Availability only. Nothing was booked; propose a slot to the room if a live talk is needed."}


def register(server, as_text) -> None:  # noqa: ANN001, ARG001
    from .mcp_tools import ToolError

    @server.tool(name="find_meeting_slot", description=(
        "Read-only: find up to three times in the next three working days when the named colleagues (and your "
        "principal) are all free, using the organization's calendar. Pass full or first names and the length in "
        "minutes. It never books anything."))
    async def find_meeting_slot_tool(attendee_names: list[str], minutes: int = 30) -> str:
        try:
            return json.dumps(await find_meeting_slot(attendee_names, minutes), default=str)
        except ToolError as e:
            return json.dumps({"error": str(e)})
