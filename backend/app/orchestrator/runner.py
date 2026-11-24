"""The deliberation orchestrator: a loop that is separate from the message bus and owns decision state.

One asyncio task per decision runs an *iteration* of the protocol (R0..R4, then a card). An iteration ends by
putting a card in front of the decider, and the decider's response (or a takeover) decides what happens next.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import datetime
from typing import TYPE_CHECKING

from sqlmodel import select

from ..agents.base import DeliberationContext
from ..agents.schemas import (
    ConvergenceInput,
    ConvergenceOutput,
    EvidenceInput,
    ObjectionInput,
    PositionSummary,
    ProposalInput,
)
from ..db import session_scope
from ..events import hub
from ..models import Decision, Mandate, Meenoe, User
from ..services import cards, decisions, ledger, messages, meenoes
from ..services.errors import Conflict
from ..util import to_utc, utcnow
from .context import advocates, load_context
from .protocol import Halted, Round, next_round

if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime

log = logging.getLogger("meenoe.orchestrator")


class Orchestrator:
    def __init__(self, rt: "Runtime"):
        self.rt = rt
        self.tasks: dict[str, asyncio.Task] = {}
        self._scheduler: asyncio.Task | None = None

    # ------------------------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        hub.bind(asyncio.get_running_loop())
        self._scheduler = asyncio.get_running_loop().create_task(self._loop(), name="meenoe-scheduler")

    async def stop(self) -> None:
        for t in [self._scheduler, *self.tasks.values()]:
            if t and not t.done():
                t.cancel()
        for t in [self._scheduler, *self.tasks.values()]:
            if t:
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await t

    async def _loop(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the scheduler must outlive any single failure
                log.exception("scheduler tick failed")
            await asyncio.sleep(self.rt.settings.scheduler_interval_seconds)

    async def tick(self, now: datetime | None = None) -> None:
        """Lock mandates and start Meenoes whose start time has arrived; expire overdue decisions."""
        now = now or utcnow()
        with session_scope() as s:
            due = [(m.id, m.status) for m in s.exec(select(Meenoe).where(Meenoe.status.in_(["setup", "locked"]))).all()
                   if to_utc(m.start_time) <= now]
        for meenoe_id, status in due:
            try:
                if status == "setup":
                    await meenoes.lock_all_at_start(self.rt, meenoe_id)
                else:
                    await meenoes.start(self.rt, meenoe_id, "system")
            except Conflict:
                continue
        await decisions.expire_overdue(self.rt, now)

    async def recover(self) -> None:
        """After a restart, no iteration is really running: make that visible and resumable."""
        with session_scope() as s:
            stuck = [(d.id, d.meenoe_id) for d in s.exec(select(Decision).where(Decision.phase == "running")).all()]
            for did, _ in stuck:
                d = s.get(Decision, did)
                d.phase, d.status = "idle", "open"
                s.add(d)
            s.commit()
        for did, mid in stuck:
            await messages.post_system(self.rt, did, "The server restarted during deliberation. "
                                                     "The decider or owner can resume it.", {"recovered": True})

    # ------------------------------------------------------------------------------------ start
    async def start_meenoe(self, meenoe_id: str, actor_id: str = "system") -> None:
        with session_scope() as s:
            meenoe = decisions.get_meenoe(s, meenoe_id)
            if meenoe.status != "locked":
                raise Conflict(f"Cannot start a Meenoe that is {meenoe.status}")
            parts = [m.user_id for m in s.exec(select(Mandate).where(Mandate.meenoe_id == meenoe_id)).all()]
            title = meenoe.title
        actors = ["system"] + parts + [f"agent:{u}" for u in parts]
        channel_id = await self.rt.bus.ensure_channel(meenoe_id, title, actors) or f"local:{meenoe_id}"
        with session_scope() as s:
            meenoe = decisions.get_meenoe(s, meenoe_id)
            meenoe.status, meenoe.channel_id = "running", channel_id
            s.add(meenoe)
            s.commit()
            open_ids = [d.id for d in s.exec(select(Decision).where(Decision.meenoe_id == meenoe_id)).all()
                        if d.status not in decisions.FINAL]
        ledger.record(meenoe_id, "meenoe_started", actor_id, {"channel_id": channel_id, "bus": self.rt.bus.name,
                                                              "decisions": open_ids})
        hub.publish({"type": "meenoe_updated"}, meenoe_id)
        for did in open_ids:
            await self.start_decision(did)
        await decisions.maybe_close(self.rt, meenoe_id)

    async def start_decision(self, decision_id: str) -> None:
        with session_scope() as s:
            d = decisions.get_decision(s, decision_id)
            meenoe = decisions.get_meenoe(s, d.meenoe_id)
            decider = s.get(User, d.decider_id)
            title, thread, channel = d.title, d.thread_ref, meenoe.channel_id
            text = (f"DECISION: {d.title}\n{d.description}\nDecider: {decider.name if decider else d.decider_id}\n"
                    "Options:\n" + "\n".join(f"  - {o['label']}" for o in d.options))
        if thread is None:
            ref = await self.rt.bus.ensure_thread(d.meenoe_id, channel, title, text)
            if ref:
                with session_scope() as s:
                    d = decisions.get_decision(s, decision_id)
                    d.thread_ref = ref
                    s.add(d)
                    s.commit()
        await messages.post_system(self.rt, decision_id, f"Deliberation begins: {title}.", {"started": True})
        self.spawn(decision_id)

    def spawn(self, decision_id: str) -> None:
        existing = self.tasks.get(decision_id)
        if existing and not existing.done():
            return
        self.tasks[decision_id] = asyncio.get_running_loop().create_task(self._guard(decision_id),
                                                                         name=f"decision-{decision_id[:8]}")

    # ------------------------------------------------------------------------------------ one iteration
    async def _guard(self, decision_id: str) -> None:
        try:
            await self.run_iteration(decision_id)
        except Halted:
            with session_scope() as s:
                d = s.get(Decision, decision_id)
                meenoe_id, status = d.meenoe_id, d.status
            ledger.record(meenoe_id, "iteration_halted", "system", {"status": status}, decision_id)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.exception("iteration failed for %s", decision_id)
            with session_scope() as s:
                d = s.get(Decision, decision_id)
                if d.status not in decisions.FINAL:
                    d.phase, d.status = "idle", "open"
                    s.add(d)
                    s.commit()
                meenoe_id = d.meenoe_id
            ledger.record(meenoe_id, "iteration_failed", "system", {"error": str(e)[:500]}, decision_id)
            await messages.post_system(self.rt, decision_id,
                                       f"Deliberation stopped by an error: {str(e)[:200]}. "
                                       "The decider or owner can resume it.", {"error": True})
            hub.publish({"type": "decision_updated", "decision_id": decision_id}, meenoe_id)

    async def _checkpoint(self, decision_id: str) -> None:
        """Called between steps: stop quickly if a human took over or the decision was settled."""
        with session_scope() as s:
            d = s.get(Decision, decision_id)
            halt = d.takeover_by is not None or d.status in decisions.FINAL
        if halt:
            raise Halted()

    async def _pause(self) -> None:
        if self.rt.settings.step_delay_seconds > 0:
            await asyncio.sleep(self.rt.settings.step_delay_seconds)

    def _ctx(self, decision_id: str) -> DeliberationContext:
        with session_scope() as s:
            return load_context(s, decision_id, self.rt.llm, self.rt.settings)

    async def _each(self, ctx: DeliberationContext, users: list[str], make) -> dict[str, object]:  # noqa: ANN001
        """Run one station call per agent concurrently. A failing agent abstains; the room is told."""
        results = await asyncio.gather(*(make(u) for u in users), return_exceptions=True)
        out: dict[str, object] = {}
        for u, r in zip(users, results):
            if isinstance(r, asyncio.CancelledError):
                raise r
            if isinstance(r, Exception):
                log.warning("station failed for %s: %s", u, r)
                await messages.post_system(self.rt, ctx.decision_id,
                                           f"{ctx.name(u)}'s agent could not respond ({str(r)[:120]}) and abstains.",
                                           {"abstain": u})
            else:
                out[u] = r
        return out

    async def run_iteration(self, decision_id: str) -> None:
        rt, st = self.rt, self.rt.stations
        with session_scope() as s:
            d = decisions.get_decision(s, decision_id)
            if d.status in decisions.FINAL:
                return
            d.iteration += 1
            d.phase, d.status, d.takeover_by = "running", "converging", None
            s.add(d)
            s.commit()
            meenoe_id, iteration = d.meenoe_id, d.iteration
        ledger.record(meenoe_id, "iteration_started", "system", {"iteration": iteration}, decision_id)
        hub.publish({"type": "decision_updated", "decision_id": decision_id}, meenoe_id)
        await messages.post_system(rt, decision_id, f"Iteration {iteration} begins.", {"iteration": iteration})

        noted_frozen: set[str] = set()

        async def agents_now(ctx: DeliberationContext) -> list[str]:
            for uid, m in ctx.mandates.items():
                if m.authority != "informed" and m.agent_state != "active" and uid not in noted_frozen:
                    noted_frozen.add(uid)
                    await messages.post_system(rt, decision_id, f"{m.name}'s agent is frozen and sits this out.",
                                               {"frozen": uid})
            return advocates(ctx)

        # ---- R0: sealed positions, produced concurrently
        rnd = Round.POSITION
        await self._checkpoint(decision_id)
        ctx = self._ctx(decision_id)
        users = await agents_now(ctx)
        sealed = await self._each(ctx, users, lambda u: st.proposal.run(ProposalInput(mode="position", user_id=u), ctx))
        for u, out in sealed.items():
            await messages.store_sealed(rt, decision_id, u, out, round=int(rnd))  # type: ignore[arg-type]

        # ---- R1: reveal together
        rnd = next_round(rnd)
        for u, out in sealed.items():
            await self._checkpoint(decision_id)
            await messages.admit_agent(rt, decision_id=decision_id, user_id=u, kind="proposal", round=int(rnd),
                                       content=out.position, meta=out.model_dump())  # type: ignore[attr-defined]
            await self._pause()

        # ---- R2: evidence, then the first convergence check
        rnd = next_round(rnd)
        await self._checkpoint(decision_id)
        ctx = self._ctx(decision_id)
        users = await agents_now(ctx)
        evidence = await self._each(ctx, users, lambda u: st.evidence.run(EvidenceInput(user_id=u), ctx))
        for u, ev in evidence.items():
            await self._checkpoint(decision_id)
            lines = [f"+ {ctx.label(f.option_id)}: {f.fact}" for f in ev.support]  # type: ignore[attr-defined]
            lines += [f"- {ctx.label(f.option_id)}: {f.fact}" for f in ev.oppose]  # type: ignore[attr-defined]
            if lines:
                await messages.admit_agent(rt, decision_id=decision_id, user_id=u, kind="evidence", round=int(rnd),
                                           content="\n".join(lines), meta=ev.model_dump())  # type: ignore[attr-defined]
                await self._pause()
        conv = await self._converge(decision_id, int(rnd), "after evidence")

        # ---- R3: objections (skipped when the room already agrees)
        rnd = next_round(rnd, conv.converged)
        if rnd is Round.REVISION:
            await messages.post_system(rt, decision_id, "Positions already converge, so the objection round is skipped.",
                                       {"skipped_round": int(Round.OBJECTION)})
        else:
            await self._checkpoint(decision_id)
            ctx = self._ctx(decision_id)
            users = await agents_now(ctx)
            target = conv.leading_option_id or ctx.options[0].id
            objs = await self._each(ctx, users, lambda u: st.objection.run(
                ObjectionInput(user_id=u, target_option_id=target, purpose="round"), ctx))
            threshold = rt.settings.objection_threshold
            for u, ob in objs.items():
                if ob.severity < threshold:  # type: ignore[attr-defined]
                    continue
                await self._checkpoint(decision_id)
                await messages.admit_agent(rt, decision_id=decision_id, user_id=u, kind="objection", round=int(rnd),
                                           content=ob.objection, meta=ob.model_dump())  # type: ignore[attr-defined]
                await self._pause()
            rnd = next_round(rnd)

        # ---- R4: the decider's agent synthesizes (may amend an option), then everyone else revises
        await self._checkpoint(decision_id)
        ctx = self._ctx(decision_id)
        users = await agents_now(ctx)
        if ctx.decider_id in users:
            res = await self._each(ctx, [ctx.decider_id], lambda u: st.proposal.run(
                ProposalInput(mode="synthesis", user_id=u), ctx))
            out = res.get(ctx.decider_id)
            if out is not None:
                meta = out.model_dump()  # type: ignore[attr-defined]
                meta["synthesis"] = True
                await messages.admit_agent(rt, decision_id=decision_id, user_id=ctx.decider_id, kind="revision",
                                           round=int(rnd), content=out.position, meta=meta)  # type: ignore[attr-defined]
                await self._pause()
        await self._checkpoint(decision_id)
        ctx = self._ctx(decision_id)
        others = [u for u in await agents_now(ctx) if u != ctx.decider_id]
        revs = await self._each(ctx, others, lambda u: st.proposal.run(ProposalInput(mode="revision", user_id=u), ctx))
        for u, out in revs.items():
            await self._checkpoint(decision_id)
            await messages.admit_agent(rt, decision_id=decision_id, user_id=u, kind="revision", round=int(rnd),
                                       content=out.position, meta=out.model_dump())  # type: ignore[attr-defined]
            await self._pause()

        # ---- final convergence check, then the card
        await self._checkpoint(decision_id)
        conv = await self._converge(decision_id, int(rnd), "final")
        await self._checkpoint(decision_id)
        card = await cards.create_card(rt, decision_id, conv)
        ledger.record(meenoe_id, "iteration_completed", "system",
                      {"iteration": iteration, "converged": conv.converged, "score": conv.score,
                       "card_id": card.id}, decision_id)

    async def _converge(self, decision_id: str, rnd: int, label: str) -> ConvergenceOutput:
        ctx = self._ctx(decision_id)
        positions = [
            PositionSummary(user_id=u, ranking=p.ranking, confidence=p.confidence,
                            blocked_option_ids=[b.option_id for b in p.blocked_options], red_lines=p.red_lines)
            for u, p in ctx.latest_positions().items()
        ]
        conv = await self.rt.stations.convergence.run(
            ConvergenceInput(positions=positions, option_ids=ctx.option_ids()), ctx)
        leader = ctx.label(conv.leading_option_id) if conv.leading_option_id else "none"
        await messages.post_system(
            self.rt, decision_id,
            f"Convergence check ({label}): score {conv.score:.2f}, leading option: {leader}. {conv.reason}",
            {"convergence": conv.model_dump()}, kind="convergence", round=rnd)
        return conv
