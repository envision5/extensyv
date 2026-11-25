"""Prompt files and the card rules that are enforced in code, not in the prompt."""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

import pytest

from app.agents import default_stations
from app.agents.card import NO_CONSENSUS
from app.agents.schemas import CardInput, CardOutput, ConvergenceOutput, Faction, ObjectionOutput, ProposalOutput
from app.llm.client import MockClient
from tests.test_units import make_ctx

PROMPTS = Path(__file__).resolve().parents[1] / "app" / "llm" / "prompts"


@pytest.mark.parametrize("path", sorted(PROMPTS.glob("*.md")), ids=lambda p: p.name)
def test_prompt_files_contain_no_control_characters(path):
    """A `\\r`, `\\b` or `\\a` written into a prompt by mistake silently renames a field ("\\recommendation")."""
    bad = [(n, repr(line)) for n, line in enumerate(path.read_text(encoding="utf-8").split("\n"), 1)
           if re.search(r"[\x00-\x08\x0b-\x1f\x7f]", line)]
    assert not bad, f"{path.name} has control characters: {bad}"


@pytest.mark.parametrize("prompt, schema, fields", [
    ("card.md", CardOutput, ["summary", "recommendation", "confidence", "stakes", "reversible", "factions"]),
    ("proposal.md", ProposalOutput, ["position", "ranking", "confidence", "red_lines", "blocked_options",
                                     "amended_option"]),
])
def test_prompts_name_the_schema_fields_the_model_must_return(prompt, schema, fields):
    text = (PROMPTS / prompt).read_text(encoding="utf-8")
    for name in fields:
        assert name in schema.model_fields, f"{name} is not a field of {schema.__name__}"
        assert re.search(rf"(?<![A-Za-z_]){name}(?![A-Za-z_])", text), f"{prompt} does not mention `{name}`"


def test_a_split_card_never_carries_a_recommendation_whatever_the_model_wrote():
    class Overconfident(MockClient):
        async def structured(self, **kw):  # a model that ignores "set recommendation to 'No consensus'"
            return CardOutput(summary="s", recommendation="Approve", strongest_objection="x")

    ctx = make_ctx()
    ctx.llm = Overconfident()
    conv = ConvergenceOutput(converged=False, score=0.2, reason="split", leading_option_id="a",
                             factions=[Faction(option_id="a", user_ids=["alice"])])
    objection = ObjectionOutput(objection="Locks you in.", severity=0.7)
    split = asyncio.run(default_stations().card.run(
        CardInput(kind="disagreement", leading_option_id="a", convergence=conv, objection=objection), ctx))
    assert split.recommendation == NO_CONSENSUS
    agreed = asyncio.run(default_stations().card.run(
        CardInput(kind="recommendation", leading_option_id="a", convergence=conv, objection=objection), ctx))
    assert agreed.recommendation == "Approve"
