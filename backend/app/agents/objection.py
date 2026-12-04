"""ObjectionStation (red team). Asked ONLY for the strongest disconfirming fact against a target option,
computed against one principal's mandate and the owner's constraints. The card synthesizer never writes
this text: the runtime copies whatever this station returns."""
from __future__ import annotations

from .base import DeliberationContext, advocate_prompt, dumps
from .offline import offline_objection
from .schemas import ObjectionInput, ObjectionOutput


class ObjectionStation:
    name = "objection"
    input_schema = ObjectionInput
    output_schema = ObjectionOutput

    async def run(self, inp: ObjectionInput, ctx: DeliberationContext) -> ObjectionOutput:
        target = ctx.option(inp.target_option_id)
        if target is None:
            raise ValueError(f"unknown option {inp.target_option_id}")
        voice = "Address the principal as 'you'." if inp.purpose == "card" else \
            "Refer to the principal in the third person; you are speaking to the room."
        user = dumps({
            "task": f"Give the single strongest fact AGAINST option '{target.label}' ({target.id}), "
                    f"computed against this principal's mandate and the owner constraints. {voice} "
                    "If there is no real objection say so with a low severity.",
            "target_option": target.model_dump(exclude_none=True),
            "context": ctx.brief(inp.user_id),
        })
        out = await ctx.agent_llm(inp.user_id).structured(
            station=self.name, system=advocate_prompt("objection"), user=user, schema=ObjectionOutput,
            offline=lambda: offline_objection(inp, ctx),
        )
        out.option_id = target.id
        return out