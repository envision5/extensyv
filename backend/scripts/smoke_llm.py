"""One real call per station against the configured model. Prints the validated outputs and timings.

    python scripts/smoke_llm.py
"""
from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.agents import default_stations  # noqa: E402
from app.agents.base import DeliberationContext, MandateView, MessageView  # noqa: E402
from app.agents.schemas import (  # noqa: E402
    CardInput, ConvergenceOutput, EvidenceInput, ObjectionInput, Option, ProposalInput,
)
from app.config import get_settings  # noqa: E402
from app.demo_data import ACME, CONSTRAINTS, MANDATES  # noqa: E402
from app.llm.client import build_client  # noqa: E402
from app.orchestrator.constraints import parse  # noqa: E402


def context() -> DeliberationContext:
    s = get_settings()
    names = {"alice": "Alice Chen", "bob": "Bob Rivera", "carol": "Carol Okafor"}
    mandates = {
        u: MandateView(u, names[u], "decider" if u == "alice" else "consulted", m["preferences"], m["rules"],
                       m["escalation_thresholds"])
        for u, m in MANDATES.items()
    }
    return DeliberationContext(
        extensyv_id="m", title="Q4 Vendor Consolidation", objective="Decide which vendors to consolidate", agenda=[],
        constraints=parse(CONSTRAINTS), owner_id="alice", decision_id="d", decision_title=ACME["title"],
        decision_description=ACME["description"], decision_type="approval", decider_id="alice",
        deadline="2026-12-01T00:00:00Z", iteration=1, options=[Option(**o) for o in ACME["options"]],
        mandates=mandates, names=names, messages=[], llm=build_client(s), settings=s)


async def timed(label: str, coro):
    t = time.time()
    try:
        out = await coro
    except Exception as e:  # noqa: BLE001
        print(f"\n[{label}] FAILED after {time.time() - t:.1f}s: {type(e).__name__}: {e}")
        return None
    print(f"\n[{label}] {time.time() - t:.1f}s\n{out.model_dump_json(indent=1, exclude_none=True)}")
    return out


async def main() -> int:
    s = get_settings()
    print(f"provider={s.llm_provider} base={s.llm_base_url} model={s.model_for('proposal')}")
    if s.llm_provider == "mock":
        print("LLM_PROVIDER is mock; nothing to test.")
        return 1
    ctx, st = context(), default_stations()
    ok = True
    for who in ("alice", "bob", "carol"):
        ok &= await timed(f"proposal/{who}", st.proposal.run(ProposalInput(mode="position", user_id=who), ctx)) is not None
    ok &= await timed("evidence/bob", st.evidence.run(EvidenceInput(user_id="bob"), ctx)) is not None
    obj = await timed("objection/alice vs acme-18",
                      st.objection.run(ObjectionInput(user_id="alice", target_option_id="acme-18", purpose="card"), ctx))
    ok &= obj is not None
    if obj:
        conv = ConvergenceOutput(converged=True, score=0.9, reason="demo", leading_option_id="acme-18")
        ok &= await timed("card", st.card.run(CardInput(leading_option_id="acme-18", objection=obj, convergence=conv),
                                              ctx)) is not None
    print("\nALL STATIONS OK" if ok else "\nSOME STATIONS FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
