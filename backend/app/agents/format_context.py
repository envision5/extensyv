"""The read-only context a meeting-format station sees (the format counterpart of DeliberationContext).
It has the attributes the harness wrapper needs (decision_id, title, decider_id, mandate()) so the same
AgenticStation runs format stations through each principal's full agent."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from ..config import Settings
from ..llm.client import LLMClient
from .base import MandateView


@dataclass
class FormatContext:
    extensyv_id: str
    org_id: str
    title: str
    objective: str
    agenda: list[str]
    format: str
    effort: str
    config: dict
    owner_id: str
    decider_id: str  # the owner, or format_config.decider_id (prioritization)
    mandates: dict[str, MandateView]
    names: dict[str, str]
    entries: list[dict]  # public entries so far: {"id","user_id","actor_kind","round","kind","content","payload"}
    inputs: dict[str, dict] = field(default_factory=dict)  # per principal: posted updates, open items, activity
    llm: LLMClient | None = None
    settings: Settings | None = None
    traces: dict = field(default_factory=dict)
    constraints: list = field(default_factory=list)
    signoff_roles: set[str] = field(default_factory=set)

    @property
    def decision_id(self) -> str:
        """Key for harness sessions and agent tokens (formats have no decision row)."""
        return f"format-{self.extensyv_id}"

    def agent_llm(self, user_id: str):  # noqa: ANN201
        """The model client for this person's agent: calls go to the model they chose."""
        from ..llm.choice import AgentLLM
        view = self.mandates.get(user_id)
        return AgentLLM(self.llm, view.agent_model if view else None)
    def name(self, user_id: str) -> str:
        return self.names.get(user_id, user_id)

    def mandate(self, user_id: str) -> MandateView:
        return self.mandates[user_id]

    def of_kind(self, kind: str, round: int | None = None) -> list[dict]:
        return [e for e in self.entries if e["kind"] == kind and (round is None or e["round"] == round)]

    def brief(self, user_id: str | None = None, entry_limit: int = 60) -> dict[str, Any]:
        """Plain JSON for a model. Includes `user_id`'s private mandate and inputs, never anyone else's."""
        brief: dict[str, Any] = {
            "extensyv": {"title": self.title, "objective": self.objective, "agenda": self.agenda},
            "format": self.format,
            "inputs": self.config,
            "participants": [{"user_id": uid, "name": m.name, "authority": m.authority}
                             for uid, m in self.mandates.items()],
            "contributions": [f"[r{e['round']} {e['kind'].upper()}] {self._who(e)}: {e['content']}"
                              for e in self.entries[-entry_limit:]],
        }
        if user_id:
            m = self.mandate(user_id)
            brief["you"] = {"principal": m.name, "user_id": user_id, "authority": m.authority,
                            "preferences": m.preferences, "rules": m.rules,
                            "escalation_thresholds": m.escalation_thresholds}
            if self.inputs.get(user_id):
                brief["your_inputs"] = self.inputs[user_id]
        return brief

    def _who(self, e: dict) -> str:
        if e["actor_kind"] == "system":
            return "SYSTEM"
        name = self.name(e["user_id"])
        return f"{name}'s agent" if e["actor_kind"] == "agent" else f"HUMAN {name}"
