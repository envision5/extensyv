"""ProposalStation: a principal's agent states a ranked position (round 0), revises it (round 4) or
synthesizes (decider's agent only). Output is validated and normalised before the orchestrator sees it."""
from __future__ import annotations

from .base import DeliberationContext, advocate_prompt, dumps
from .offline import offline_proposal
from .schemas import ProposalInput, ProposalOutput

TASKS = {
    "position": "Round 0 (sealed). State your principal's initial ranked position. Nobody else sees it until round 1.",
    "revision": "Round 4. Revise your ranking in light of the proposals, evidence, objections and human directives "
                "in the transcript. Rank ALL current options.",
    "synthesis": "Round 4 synthesis. You are the decider's agent. Draft the best resolution. If a human directive "
                 "asks for different terms, you may add `amended_option` (the system assigns its id and checks "
                 "it against the owner's constraints). Do not exceed your principal's rights: you cannot decide.",
}


class ProposalStation:
    name = "proposal"
    input_schema = ProposalInput
    output_schema = ProposalOutput

    async def run(self, inp: ProposalInput, ctx: DeliberationContext) -> ProposalOutput:
        user = dumps({"task": TASKS[inp.mode], "mode": inp.mode, "context": ctx.brief(inp.user_id)})
        out = await ctx.agent_llm(inp.user_id).structured(
            station=self.name, system=advocate_prompt("proposal"), user=user, schema=ProposalOutput,
            offline=lambda: offline_proposal(inp, ctx),
        )
        return normalise(out, ctx)


def normalise(out: ProposalOutput, ctx: DeliberationContext) -> ProposalOutput:
    """Drop unknown/duplicate option ids and append anything the model left out, so the ranking is total."""
    valid = ctx.option_ids()
    seen: list[str] = []
    for oid in out.ranking:
        if oid in valid and oid not in seen:
            seen.append(oid)
    seen += [oid for oid in valid if oid not in seen]
    out.ranking = seen
    out.blocked_options = [b for b in out.blocked_options if b.option_id in valid]
    return out