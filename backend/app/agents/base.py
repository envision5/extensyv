"""The Station interface and the read-only context every station receives.

A station is `async run(input, ctx) -> output`, backed by one structured LLM call (or, later, a micro-model).
Replace any station by registering another object with the same `name` and schemas in `agents/__init__.py`;
nothing in `orchestrator/` or `api/` depends on how a station is implemented.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from string import Template
from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel

from ..config import Settings
from ..llm.client import LLMClient
from ..orchestrator.constraints import Constraint
from .schemas import Option, ProposalOutput

PROMPT_DIR = Path(__file__).resolve().parent.parent / "llm" / "prompts"


@dataclass
class MandateView:
    user_id: str
    name: str
    authority: str  # effective authority on this decision: decider | consulted | informed
    preferences: dict
    rules: list[str]
    escalation_thresholds: dict
    agent_state: str = "active"
    agent_model: str | None = None  # the catalog model this person chose for their agent (None: the organization's default)


@dataclass
class MessageView:
    id: str
    seq: int
    actor_id: str
    actor_kind: str
    iteration: int
    round: int
    kind: str
    content: str
    meta: dict
    visible: bool = True


@dataclass
class DeliberationContext:
    extensyv_id: str
    title: str
    objective: str
    agenda: list[str]
    constraints: list[Constraint]
    owner_id: str
    decision_id: str
    decision_title: str
    decision_description: str
    decision_type: str
    decider_id: str
    deadline: str
    iteration: int
    options: list[Option]
    mandates: dict[str, MandateView]
    names: dict[str, str]
    messages: list[MessageView]  # public messages only (sealed round-0 positions are excluded)
    signoff_roles: set[str] = field(default_factory=set)
    llm: LLMClient | None = None
    settings: Settings | None = None
    # agent harness traces of this context's station runs, keyed by (station, user id); see agents/agentic.py
    traces: dict = field(default_factory=dict)
    format: str = "decision"  # the Extensyv's format (decision | governance | incident)
    effort: str = "standard"  # fast | standard | thorough (only the harness stations read it)

    # ---- lookups
    def agent_llm(self, user_id: str):  # noqa: ANN201
        """The model client for this person's agent: calls go to the model they chose."""
        from ..llm.choice import AgentLLM
        view = self.mandates.get(user_id)
        return AgentLLM(self.llm, view.agent_model if view else None)
    def name(self, user_id: str) -> str:
        return self.names.get(user_id, user_id)

    def mandate(self, user_id: str) -> MandateView:
        return self.mandates[user_id]

    def option(self, option_id: str | None) -> Option | None:
        return next((o for o in self.options if o.id == option_id), None)

    def option_ids(self) -> list[str]:
        return [o.id for o in self.options]

    def label(self, option_id: str | None) -> str:
        o = self.option(option_id)
        return o.label if o else str(option_id)

    def directives(self) -> list[MessageView]:
        """Human guidance, across iterations, oldest first."""
        return [m for m in self.messages if m.actor_kind == "human"]

    def latest_positions(self) -> dict[str, ProposalOutput]:
        """Latest public ranking per advocate in the current iteration (proposal, then revisions)."""
        out: dict[str, ProposalOutput] = {}
        for m in self.messages:
            if m.iteration == self.iteration and m.actor_kind == "agent" and m.kind in ("proposal", "revision"):
                try:
                    out[m.actor_id.removeprefix("agent:")] = ProposalOutput.model_validate(m.meta)
                except Exception:  # noqa: BLE001 - a malformed legacy message must not break the round
                    continue
        return out

    def objections(self, option_id: str | None = None) -> list[MessageView]:
        return [m for m in self.messages if m.iteration == self.iteration and m.kind == "objection"
                and m.actor_kind == "agent" and (option_id is None or m.meta.get("option_id") == option_id)]

    # ---- prompt payload
    def brief(self, user_id: str | None = None, transcript_limit: int = 40) -> dict[str, Any]:
        """Everything a model needs, as plain JSON. Includes `user_id`'s private mandate, never anyone else's."""
        brief: dict[str, Any] = {
            "extensyv": {"title": self.title, "objective": self.objective, "agenda": self.agenda},
            "owner_constraints": [{"label": c.label, "kind": c.kind, "params": c.params} for c in self.constraints],
            "decision": {
                "title": self.decision_title, "description": self.decision_description,
                "type": self.decision_type, "decider": self.name(self.decider_id), "deadline": self.deadline,
                "options": [o.model_dump(exclude_none=True) for o in self.options],
            },
            "iteration": self.iteration,
            "transcript": [self._line(m) for m in self.messages[-transcript_limit:]],
            "human_directives": [m.content for m in self.directives()],
        }
        if user_id:
            m = self.mandate(user_id)
            brief["you"] = {
                "principal": m.name, "authority": m.authority, "preferences": m.preferences, "rules": m.rules,
                "escalation_thresholds": m.escalation_thresholds,
            }
        return brief

    def _line(self, m: MessageView) -> str:
        who = self.name(m.actor_id.removeprefix("agent:")) + ("'s agent" if m.actor_kind == "agent" else "")
        if m.actor_kind == "system":
            who = "SYSTEM"
        if m.actor_kind == "human":
            who = f"HUMAN {who}"
        return f"[iter {m.iteration} r{m.round} {m.kind.upper()}] {who}: {m.content}"


@runtime_checkable
class Station(Protocol):
    name: str
    input_schema: type[BaseModel]
    output_schema: type[BaseModel]

    async def run(self, inp: BaseModel, ctx: DeliberationContext) -> BaseModel: ...


def load_prompt(name: str, **values: str) -> str:
    text = (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")
    return Template(text).safe_substitute(**values)


def advocate_prompt(station: str) -> str:
    """The shared advocate discipline, then the station's own job.

    One copy of "the mandate is the lens, agreement is not the goal" for every station: when it lived in each file
    the three drifted, and the evidence and objection rounds stopped enforcing it at all.
    """
    return f"{load_prompt('advocate')}\n\n---\n\n{load_prompt(station)}"


def dumps(payload: Any) -> str:
    return json.dumps(payload, indent=2, default=str)
