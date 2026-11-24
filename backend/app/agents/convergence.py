"""ConvergenceStation: structured scoring. v0.1 is the deterministic rule in orchestrator/convergence.py;
a trained micro-model can replace this class without touching the orchestrator."""
from __future__ import annotations

from .base import DeliberationContext
from .schemas import ConvergenceInput, ConvergenceOutput


class ConvergenceStation:
    name = "convergence"
    input_schema = ConvergenceInput
    output_schema = ConvergenceOutput

    async def run(self, inp: ConvergenceInput, ctx: DeliberationContext) -> ConvergenceOutput:
        from ..orchestrator import convergence  # local import: orchestrator.convergence imports agents.schemas

        threshold = ctx.settings.convergence_threshold if ctx.settings else 0.85
        return convergence.evaluate(inp, threshold)