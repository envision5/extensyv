"""The two model calls a flow makes. Both are one structured call with an offline version, like every other station.
- proposer: adapts a template to the outcome (add or remove a few steps). It cannot waive a reserved action: the gate
  holds those steps whatever the model writes.
- draft: writes the text of a `draft_document` step for a person to review.
When the model cannot produce valid output the proposer abstains (the flow keeps the plain template and says so) and
a draft step fails, so a person sees it and retries. Nothing silently falls back to made-up text.
"""
from __future__ import annotations
import json
from typing import Any
from pydantic import BaseModel, Field
from ..agents.base import load_prompt
class StepSpec(BaseModel):
    key: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")
    kind: str
    title: str = Field(max_length=300)
    params: dict[str, Any] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list, max_length=10)
    owner: str = "owner"
    due_days: float = Field(default=7, ge=0, le=365)
class FlowChange(BaseModel):
    add: list[StepSpec] = Field(default_factory=list, max_length=3)
    remove: list[str] = Field(default_factory=list, max_length=10)
    note: str = ""
class DraftOutput(BaseModel):
    title: str = Field(max_length=200)
    body: str = Field(max_length=20000)
def _words(*parts: Any) -> str:
    return " ".join(str(p) for p in parts if p)
def offline_change(brief: dict[str, Any]) -> FlowChange:
    """No model: add a review when the chosen option commits to a long term and the template has none."""
    keys = {s["key"] for s in brief["template"]["steps"]}
    term = (brief["decision"].get("option") or {}).get("term_months")
    kinds = {s["kind"] for s in brief["template"]["steps"]}
    if isinstance(term, (int, float)) and term >= 12 and "spawn_extensyv" not in kinds and "review" not in keys:
        last = brief["template"]["steps"][-1]["key"] if brief["template"]["steps"] else None
        return FlowChange(add=[StepSpec(
            key="review", kind="spawn_extensyv", title="Review the commitment before it renews",
            params={"title": "Review: " + brief["decision"]["title"], "objective": "Is this still the right call?",
                    "in_days": max(30, int(term * 30 * 0.75))}, depends_on=[last] if last else [])],
            note=f"Added a review step because the chosen option runs {int(term)} months.")
    return FlowChange(note="Kept the template as it is.")
def offline_draft(brief: dict[str, Any]) -> DraftOutput:
    d, m = brief["decision"], brief["extensyv"]
    option = d.get("option") or {}
    lines = [f"Decision: {d.get('title', '')}", f"Outcome: {option.get('label', '')}"]
    for k in ("amount", "term_months"):
        if option.get(k) is not None:
            lines.append(f"{k.replace('_', ' ').capitalize()}: {option[k]}")
    if m.get("objective"):
        lines.append(f"Purpose of the meeting: {m['objective']}")
    lines.append("")
    lines.append(brief["purpose"])
    return DraftOutput(title=_words("Summary:", d.get("title", ""))[:100], body="\n".join(lines))
async def propose_change(llm: Any, brief: dict[str, Any]) -> FlowChange:
    return await llm.structured(station="flow_proposer", system=load_prompt("flow_proposer"),
                                user=json.dumps(brief, default=str, indent=2), schema=FlowChange,
                                offline=lambda: offline_change(brief))
async def draft(llm: Any, brief: dict[str, Any]) -> DraftOutput:
    return await llm.structured(station="flow_draft", system=load_prompt("flow_draft"),
                                user=json.dumps(brief, default=str, indent=2), schema=DraftOutput,
                                offline=lambda: offline_draft(brief))
