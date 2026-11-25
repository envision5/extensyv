"""CardStation: the one-screen artifact. It cannot be produced without an objector's output, and whatever
it writes in `strongest_objection` is replaced by the objector's text (enforced here, not in the prompt)."""
from __future__ import annotations

from .base import DeliberationContext, dumps, load_prompt
from .offline import offline_card
from .schemas import CardInput, CardOutput


NO_CONSENSUS = "No consensus"


class CardStation:
    name = "card"
    input_schema = CardInput
    output_schema = CardOutput

    async def run(self, inp: CardInput, ctx: DeliberationContext) -> CardOutput:
        if not inp.objection.objection.strip():
            raise ValueError("A card cannot be synthesized without the objector's strongest objection.")
        leader = ctx.option(inp.leading_option_id)
        user = dumps({
            "task": "Write the card for the decider." if inp.kind == "recommendation" else
                    "The agents could not converge. Write a disagreement card: describe each faction in plain "
                    "language in `factions`, set recommendation to 'No consensus'.",
            "kind": inp.kind,
            "leading_option": leader.model_dump(exclude_none=True) if leader else None,
            "convergence": inp.convergence.model_dump(),
            "strongest_objection_from_red_team": inp.objection.objection,
            "context": ctx.brief(ctx.decider_id),
        })
        out = await ctx.llm.structured(
            station=self.name, system=load_prompt("card"), user=user, schema=CardOutput,
            offline=lambda: offline_card(inp, ctx),
        )
        out.strongest_objection = inp.objection.objection  # the red-team rule, enforced in code
        if inp.kind == "disagreement":
            out.recommendation = NO_CONSENSUS  # a split card never carries a recommendation, whatever the model wrote
        valid = set(ctx.option_ids())
        out.factions = [f for f in out.factions if f.option_id in valid]
        return out