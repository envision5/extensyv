"""Extensyv's MCP tool server for advocate agents (Streamable HTTP at /mcp).

Every call carries a bearer token minted for one agent run (agent_token.py). The token fixes the organization,
Extensyv, decision and principal, so an agent can read its own principal's mandate and no one else's, and only
decisions its principal takes part in. Tools are read-only: the runtime alone admits messages and commits decisions.
"""
from __future__ import annotations

import contextvars
import json
import re
from typing import Any

from sqlmodel import select
from starlette.types import ASGIApp, Receive, Scope, Send

from .. import tenancy
from ..db import session_scope
from ..models import Card, Commitment, Decision, DeliberationMessage, LedgerEvent, Mandate, Extensyv, User
from ..orchestrator import constraints
from ..util import iso
from .agent_token import AgentScope, verify

current_scope: contextvars.ContextVar[AgentScope | None] = contextvars.ContextVar("agent_scope", default=None)
TRANSCRIPT_LIMIT = 60
INSTRUCTIONS = ("Tools for one Extensyv advocate agent. They read the decision you are deliberating, your principal's "
                "private mandate, check proposed terms against the owner's constraints, compute contract costs and "
                "look up how this organization decided similar questions before. They never change anything.")


class ToolError(Exception):
    pass


def _scope() -> AgentScope:
    scope = current_scope.get()
    if scope is None:
        raise ToolError("not authorised")
    return scope


def _load(s, scope: AgentScope) -> tuple[Extensyv, Decision]:  # noqa: ANN001
    m, d = s.get(Extensyv, scope.extensyv_id), s.get(Decision, scope.decision_id)
    if not m or not d or d.extensyv_id != m.id or m.org_id != scope.org_id:
        raise ToolError("decision not found")
    return m, d


def _names(s, ids: set[str]) -> dict[str, str]:  # noqa: ANN001
    return {u.id: u.name for u in s.exec(select(User).where(User.id.in_(ids))).all()} if ids else {}


# ----------------------------------------------------------------------------------------------- tool bodies
def decision_context() -> dict[str, Any]:
    scope = _scope()
    with tenancy.as_tenant(scope.org_id), session_scope() as s:
        m, d = _load(s, scope)
        mandates = s.exec(select(Mandate).where(Mandate.extensyv_id == m.id)).all()
        msgs = s.exec(select(DeliberationMessage).where(
            DeliberationMessage.decision_id == d.id, DeliberationMessage.visible == True)  # noqa: E712
            .order_by(DeliberationMessage.seq)).all()
        names = _names(s, {x.user_id for x in mandates} | {x.actor_id.removeprefix("agent:") for x in msgs})

        def who(actor: str, kind: str) -> str:
            if kind == "system":
                return "SYSTEM"
            name = names.get(actor.removeprefix("agent:"), actor)
            return f"{name}'s agent" if kind == "agent" else f"HUMAN {name}"
        return {
            "extensyv": {"title": m.title, "objective": m.objective, "agenda": m.agenda},
            "owner_constraints": [{"label": c.get("label"), "kind": c["kind"], "params": c.get("params", {})}
                                  for c in m.constraints],
            "decision": {"title": d.title, "description": d.description, "type": d.decision_type,
                         "decider": names.get(d.decider_id, d.decider_id), "deadline": iso(d.deadline),
                         "iteration": d.iteration, "status": d.status, "options": d.options},
            "you_represent": names.get(scope.user_id, scope.user_id),
            "participants": [{"name": names.get(x.user_id, x.user_id), "authority":
                              "decider" if x.user_id == d.decider_id else x.authority_level,
                              "agent_state": x.agent_state} for x in mandates],
            "transcript": [f"[iter {x.iteration} r{x.round} {x.kind}] {who(x.actor_id, x.actor_kind)}: {x.content}"
                           for x in msgs[-TRANSCRIPT_LIMIT:]],
        }


def my_mandate() -> dict[str, Any]:
    scope = _scope()
    with tenancy.as_tenant(scope.org_id), session_scope() as s:
        mandate = s.exec(select(Mandate).where(Mandate.extensyv_id == scope.extensyv_id,
                                               Mandate.user_id == scope.user_id)).first()
        if mandate is None:
            raise ToolError("no mandate")
        return {"principal": _names(s, {scope.user_id}).get(scope.user_id), "authority": mandate.authority_level,
                "preferences": mandate.preferences, "rules": mandate.rules,
                "escalation_thresholds": mandate.escalation_thresholds}


def check_terms(label: str, amount: float | None = None, term_months: float | None = None,
                exit_clause: bool | None = None) -> dict[str, Any]:
    scope = _scope()
    with tenancy.as_tenant(scope.org_id), session_scope() as s:
        m, _ = _load(s, scope)
        cons = constraints.parse(m.constraints)
    option = {"id": "proposed", "label": label, "amount": amount, "term_months": term_months,
              "exit_clause": exit_clause}
    violations = [v.model_dump() for v in constraints.check_option(cons, option)]
    return {"allowed": not violations, "violations": violations,
            "note": "Approval and sign-off rules are checked when the decision is committed, not here."}


def cost_comparison() -> dict[str, Any]:
    scope = _scope()
    with tenancy.as_tenant(scope.org_id), session_scope() as s:
        _, d = _load(s, scope)
        options = d.options
    rows = []
    for o in options:
        amount, term = o.get("amount"), o.get("term_months")
        total = round(amount * term / 12, 2) if amount is not None and term else None
        rows.append({"option_id": o["id"], "label": o["label"], "amount_per_year": amount, "term_months": term,
                     "monthly": round(amount / 12, 2) if amount is not None else None,
                     "total_commitment": total})
    priced = [r for r in rows if r["amount_per_year"] is not None]
    if priced:
        cheapest = min(priced, key=lambda r: r["amount_per_year"])
        for r in priced:
            r["vs_cheapest_per_year"] = round(r["amount_per_year"] - cheapest["amount_per_year"], 2)
            r["vs_cheapest_pct"] = (round(100 * r["vs_cheapest_per_year"] / cheapest["amount_per_year"], 1)
                                    if cheapest["amount_per_year"] else None)
    return {"options": rows, "units": "amounts are per year in dollars; total = amount * term / 12"}


def precedents(query: str, limit: int = 5) -> dict[str, Any]:
    """Earlier decisions in this organization that the principal took part in, matched by words in the query."""
    scope = _scope()
    words = {w for w in re.findall(r"[a-z0-9]{3,}", query.lower())}
    with tenancy.as_tenant(scope.org_id), session_scope() as s:
        mine = set(s.exec(select(Mandate.extensyv_id).where(Mandate.user_id == scope.user_id)).all())
        rows = s.exec(select(Commitment, Decision).where(Commitment.decision_id == Decision.id,
                                                         Commitment.extensyv_id.in_(mine or {""}),
                                                         Decision.id != scope.decision_id)).all()
        found = []
        for c, d in rows:
            text = f"{d.title} {d.description} {c.summary}".lower()
            score = sum(1 for w in words if w in text)
            if score or not words:
                found.append((score, {"decision": d.title, "chosen": c.summary, "terms": c.terms,
                                      "decided_at": iso(c.created_at)}))
    found.sort(key=lambda x: -x[0])
    return {"precedents": [f for _, f in found[:max(1, min(limit, 10))]]}


def my_card() -> dict[str, Any]:
    """The card this principal was shown for this decision (the latest iteration), exactly as it was shown."""
    scope = _scope()
    with tenancy.as_tenant(scope.org_id), session_scope() as s:
        _, d = _load(s, scope)
        cards = s.exec(select(Card).where(Card.decision_id == d.id, Card.user_id == scope.user_id)
                       .order_by(Card.iteration)).all()
        if not cards:
            raise ToolError("no card has been shown to this person for this decision")
        c = cards[-1]
        p = c.payload
        return {"iteration": c.iteration, "card_type": c.card_type, "status": c.status, "shown_at": iso(c.shown_at),
                "summary": p.get("summary"), "recommendation": p.get("recommendation"),
                "recommended_option_id": p.get("recommended_option_id"),
                "strongest_objection": p.get("strongest_objection"), "stakes": p.get("stakes"),
                "reversible": p.get("reversible"), "options_shown": p.get("options_shown", []),
                "factions": p.get("factions", []), "no_consensus": p.get("no_consensus"),
                "response": c.response, "response_option_id": c.response_option_id}


def ledger_events(event_type: str | None = None, limit: int = 40) -> dict[str, Any]:
    """The append-only record of this decision: what was admitted, committed and checked, in order."""
    scope = _scope()
    with tenancy.as_tenant(scope.org_id), session_scope() as s:
        _, d = _load(s, scope)
        q = select(LedgerEvent).where(LedgerEvent.extensyv_id == d.extensyv_id, LedgerEvent.decision_id == d.id)
        if event_type:
            q = q.where(LedgerEvent.event_type == event_type)
        events = s.exec(q.order_by(LedgerEvent.seq)).all()
        names = _names(s, {e.actor_id.removeprefix("agent:") for e in events})
    rows = [{"seq": e.seq, "event_type": e.event_type, "actor": names.get(e.actor_id.removeprefix("agent:"),
                                                                        e.actor_id),
             "at": iso(e.created_at), "payload": e.payload} for e in events]
    return {"count": len(rows), "events": rows[-max(1, min(int(limit or 40), 200)):],
            "note": "The ledger holds decisions, admissions and checks, not the deliberation."}


# ----------------------------------------------------------------------------------------------- MCP server
def build_server():  # noqa: ANN201
    from mcp.server.mcpserver import MCPServer

    server = MCPServer(name="extensyv", instructions=INSTRUCTIONS, version="1.0")

    def as_text(fn, *args, **kwargs) -> str:  # noqa: ANN001
        try:
            return json.dumps(fn(*args, **kwargs), default=str)
        except ToolError as e:
            return json.dumps({"error": str(e)})

    @server.tool(name="get_decision_context", description=(
        "The decision you are deliberating: options with their terms, owner constraints, who decides, the other "
        "participants and the latest public transcript. Call it to see what changed since your last turn."))
    def get_decision_context() -> str:
        return as_text(decision_context)

    @server.tool(name="get_my_mandate", description=(
        "Your principal's private mandate: priorities, red lines, rules and escalation thresholds. Argue from it; "
        "never quote it verbatim to the room."))
    def get_my_mandate() -> str:
        return as_text(my_mandate)

    @server.tool(name="check_terms", description=(
        "Check proposed terms (label, amount per year in dollars, term in months, exit clause) against the owner's "
        "hard constraints before you propose or support them. Returns the violations, if any."))
    def check_terms_tool(label: str, amount: float | None = None, term_months: float | None = None,
                         exit_clause: bool | None = None) -> str:
        return as_text(check_terms, label, amount, term_months, exit_clause)

    @server.tool(name="compare_costs", description=(
        "Exact cost arithmetic for every option: per year, per month, total commitment over the term and the "
        "difference to the cheapest option. Use it instead of computing numbers yourself."))
    def compare_costs() -> str:
        return as_text(cost_comparison)

    @server.tool(name="search_precedents", description=(
        "How this organization decided similar questions before (only decisions your principal took part in). "
        "Pass a few keywords, e.g. vendor or contract type."))
    def search_precedents(query: str, limit: int = 5) -> str:
        return as_text(precedents, query, limit)

    @server.tool(name="get_card", description=(
        "The card your principal was shown for this decision (the latest iteration): the recommendation or the "
        "split, the options, the strongest objection and what they answered. Read it when you need to know what the "
        "person actually saw."))
    def get_card_tool() -> str:
        return as_text(my_card)

    @server.tool(name="get_ledger", description=(
        "The decision's append-only ledger events, oldest first: what was admitted, committed and checked, with "
        "sequence numbers you can cite. Filter by event_type."))
    def get_ledger_tool(event_type: str | None = None, limit: int = 40) -> str:
        return as_text(ledger_events, event_type, limit)

    from . import tools_formats, tools_integrations, tools_knowledge, tools_people
    for extension in (tools_formats, tools_integrations, tools_knowledge, tools_people):
        extension.register(server, as_text)
    return server


def build_app():  # noqa: ANN201
    """A fresh tool server as an ASGI app plus the session manager the app's lifespan must run (once per instance)."""
    from mcp.server.transport_security import TransportSecuritySettings

    server = build_server()
    # Agents call /mcp server-to-server with a bearer token, so browser Host/Origin checks do not apply.
    inner = server.streamable_http_app(
        streamable_http_path="/", json_response=True, stateless_http=True,
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))
    return AgentAuth(inner), server.session_manager


class Dispatcher:
    """Mounted at /mcp; forwards to the tool server of the current app lifespan (503 before startup)."""

    def __init__(self, current):  # noqa: ANN001
        self.current = current

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        target = self.current()
        if target is None:
            await send({"type": "http.response.start", "status": 503, "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"tool server not running"})
            return
        await target(scope, receive, send)


class AgentAuth:
    """ASGI wrapper: rejects requests without a valid agent token and exposes the scope to the tools."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode().lower(): v.decode() for k, v in scope.get("headers", [])}
        auth = headers.get("authorization", "")
        agent = verify(auth[7:].strip() if auth.lower().startswith("bearer ") else None)
        if agent is not None:
            import anyio

            from ..services import guests
            if not await anyio.to_thread.run_sync(guests.agent_scope_allowed, agent):
                agent = None  # a guest's agent loses access the moment the grant is revoked or expires
        if agent is None:
            body = b'{"error":"invalid agent token"}'
            await send({"type": "http.response.start", "status": 401,
                        "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")]})
            await send({"type": "http.response.body", "body": body})
            return
        token = current_scope.set(agent)
        try:
            await self.app(scope, receive, send)
        finally:
            current_scope.reset(token)
