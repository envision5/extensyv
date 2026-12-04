"""EvidenceStation: facts for and against options, from this principal's point of view."""
from __future__ import annotations

from .base import DeliberationContext, advocate_prompt, dumps
from .offline import offline_evidence
from .schemas import EvidenceInput, EvidenceOutput


class EvidenceStation:
    name = "evidence"
    input_schema = EvidenceInput
    output_schema = EvidenceOutput

    async def run(self, inp: EvidenceInput, ctx: DeliberationContext) -> EvidenceOutput:
        user = dumps({"task": "Round 2. Post the facts that matter to your principal, for and against the options.",
                      "context": ctx.brief(inp.user_id)})
        out = await ctx.agent_llm(inp.user_id).structured(
            station=self.name, system=advocate_prompt("evidence"), user=user, schema=EvidenceOutput,
            offline=lambda: offline_evidence(inp, ctx),
        )
        valid = set(ctx.option_ids())
        out.support = [f for f in out.support if f.option_id in valid]
        out.oppose = [f for f in out.oppose if f.option_id in valid]
        return out