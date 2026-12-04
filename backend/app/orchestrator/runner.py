"""The deliberation orchestrator: a loop that is separate from the message bus and owns decision state.

One asyncio task per decision runs an *iteration* of the protocol (R0..R4, then a card). An iteration ends by
putting a card in front of the decider, and the decider's response (or a takeover) decides what happens next.
"""
from __future__ import annotations

import asyncio
import contextlib
import logging
import time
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
from ..models import Decision, Mandate, Extensyv, User
from .. import metrics
from ..services import cards, decisions, ledger, messages, extensyvs, notify
from ..services.errors import Conflict
from ..util import to_utc, utcnow
from .context import advocates, load_context
from . import jobs, live
from .protocol import Halted, Round, next_round

if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime

log = logging.getLogger("extensyv.orchestrator")


def _with_trace(out, ctx: DeliberationContext, station: str, user_id: str) -> dict:  # noqa: ANN001
    """The station output as message metadata, plus how the agent produced it (harness trace) when known."""
    meta = out.model_dump()
    trace = ctx.traces.get((station, user_id))
    if trace:
        meta["agent"] = trace
    return meta


def _human_input_since(extensyv_id: str, since: datetime) -> bool:
    """True when a person contributed to this Extensyv after `since`.

    A pass of a format reads its input at the start and writes its artifact at the end, which takes minutes with a
    real model. Anything a person posts in between is invisible to that pass, and without this check it stays
    invisible: the digest that just went out still says "nobody has posted". The comparison is done in Python
    because SQLite hands back naive datetimes and a SQL comparison against an aware bound parameter is not
    reliable across both supported databases. A format Extensyv holds tens of entries, not thousands.
    """
    from ..models import FormatEntry
    with session_scope() as s:
        stamps = s.exec(select(FormatEntry.created_at).where(FormatEntry.extensyv_id == extensyv_id,
                                                            FormatEntry.actor_kind == "human")).all()
    return any(stamp is not None and to_utc(stamp) >= since for stamp in stamps)


class Orchestrator:
    """Runs deliberation. Web processes only enqueue jobs; worker processes (RUN_WORKER=true) execute them.

    In development one process does both, which behaves like the original in-process design.
    """

    def __init__(self, rt: "Runtime"):
        self.rt = rt
        self.worker_id = jobs.worker_id()
        self.tasks: dict[str, asyncio.Task] = {}
        self._job_of: dict[str, str] = {}  # decision id -> job id, for jobs this process runs
        self._more_iteration: set[str] = set()  # decisions whose next pass is queued once this job is released
        self._background: list[asyncio.Task] = []
        self._wake = asyncio.Event()
        self._last_hourly = 0.0
        self._last_reminders = 0.0
        self.max_concurrent = 50

    # ------------------------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        hub.bind(asyncio.get_running_loop())
        if not self.rt.settings.run_worker:
            return
        loop = asyncio.get_running_loop()
        self._wake = asyncio.Event()
        self._background = [loop.create_task(self._loop(), name="extensyv-scheduler"),
                            loop.create_task(self._worker_loop(), name="extensyv-worker"),
                            loop.create_task(self._heartbeat(), name="extensyv-heartbeat")]

    async def stop(self) -> None:
        running = [t for t in self.tasks.values() if not t.done()]
        for t in [*self._background, *running]:
            t.cancel()
        for t in [*self._background, *running]:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await t
        pool = getattr(self.rt.stations, "pool", None)
        if pool is not None:
            await asyncio.to_thread(pool.close_all)
        if self.rt.settings.run_worker:
            jobs.release_lease("scheduler", self.worker_id)
            for did in jobs.release_owned(self.worker_id):
                await self._orphaned(did, "The server restarted during deliberation.")

    async def _loop(self) -> None:
        """Singleton duties, on whichever process holds the scheduler lease."""
        while True:
            try:
                if jobs.acquire_lease("scheduler", self.worker_id, self.rt.settings.scheduler_lease_seconds):
                    await self.tick()
                    await self._reminders()
                    await self._reap()
                    await notify.deliver_pending()
                    from ..services import webhooks
                    await webhooks.deliver_pending()
                    await self._workstream_duties()
                    await self._hourly()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the scheduler must outlive any single failure
                log.exception("scheduler tick failed")
            await asyncio.sleep(self.rt.settings.scheduler_interval_seconds)

    async def _workstream_duties(self) -> None:
        """Check-in expiry, late check-in answers, integration jobs. Each isolated: one failing never stops the rest."""
        from ..services import knowledge
        try:
            await asyncio.to_thread(knowledge.expire_checkins)
        except Exception:  # noqa: BLE001
            log.exception("expire_checkins failed")
        try:
            await knowledge.deliver_late_answers(self.rt)
        except Exception:  # noqa: BLE001
            log.exception("deliver_late_answers failed")
        try:
            from ..flows import engine as flow_engine
            await flow_engine.tick(self.rt)
        except Exception:  # noqa: BLE001 - flows must never stop the scheduler
            log.exception("flow tick failed")
        try:
            from ..pings import engine as ping_engine
            await ping_engine.advance(self.rt)
        except Exception:  # noqa: BLE001 - pings must never stop the scheduler
            log.exception("ping advance failed")
        try:
            from ..assistant import series as series_service
            await series_service.tick(self.rt)
        except Exception:  # noqa: BLE001 - recurring Extensyvs must never stop the scheduler
            log.exception("series tick failed")
        try:
            from ..integrations import jobs as integration_jobs
            deliver = integration_jobs.deliver_pending
        except (ImportError, AttributeError):
            return  # the integrations workstream is not installed yet
        try:
            await deliver()
        except Exception:  # noqa: BLE001
            log.exception("integration job delivery failed")

    async def _hourly(self) -> None:
        if time.monotonic() - self._last_hourly < 3600 and self._last_hourly:
            return
        self._last_hourly = time.monotonic()
        from ..services import privacy
        from ..services import sessions as session_svc
        await asyncio.to_thread(privacy.run_retention)
        with session_scope() as s:
            session_svc.purge_expired(s)
        jobs.purge_finished()

    async def _worker_loop(self) -> None:
        settings = self.rt.settings
        while True:
            try:
                free = self.max_concurrent - sum(1 for t in self.tasks.values() if not t.done())
                if free > 0:
                    for job in jobs.claim(self.worker_id, settings.job_lease_seconds, limit=min(free, 10)):
                        self._start_job(job.id, job.decision_id, job.kind)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("worker poll failed")
            self._wake.clear()
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=settings.worker_poll_seconds)

    async def _heartbeat(self) -> None:
        while True:
            await asyncio.sleep(max(1.0, self.rt.settings.job_lease_seconds / 3))
            try:
                live = [j for d, j in self._job_of.items() if d in self.tasks and not self.tasks[d].done()]
                jobs.renew(self.worker_id, live, self.rt.settings.job_lease_seconds)
                metrics.jobs_running.set(len(live))
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                log.exception("lease renewal failed")

    def _start_job(self, job_id: str, decision_id: str, kind: str = "iteration") -> None:
        """`decision_id` is the job's subject: a decision for "iteration" jobs, an Extensyv for "format" jobs."""
        self._job_of[decision_id] = job_id

        async def run() -> None:
            ok, err = True, None
            started = utcnow()
            try:
                if kind == "format":
                    await self._guard_format(decision_id)
                else:
                    await self._guard(decision_id)
            except asyncio.CancelledError:
                raise
            except Exception as e:  # noqa: BLE001 - _guard already handles iteration errors
                ok, err = False, str(e)[:500]
            self._job_of.pop(decision_id, None)
            self.tasks.pop(decision_id, None)  # from here spawn_format queues normally instead of returning early
            jobs.finish(job_id, ok, err)
            metrics.jobs_total.labels(kind if kind == "format" else "iteration", "ok" if ok else "error").inc()
            if kind == "iteration" and ok and decision_id in self._more_iteration:
                # A pass asked for another one. Queued here, after the job is finished and this task is out of the
                # way: enqueue_iteration refuses while an active job exists, and the one we just ran was active.
                self._more_iteration.discard(decision_id)
                jobs.enqueue_iteration(decision_id)
                self._wake.set()
            else:
                self._more_iteration.discard(decision_id)
            if kind == "format" and ok and _human_input_since(decision_id, started):
                # Someone posted while the pass was running, so the artifact that just went out does not contain
                # it. One more pass folds it in. Checked here, after the job is finished and this task is out of
                # the way, so there is no moment in which a post finds a live task and a finished job at once.
                jobs.enqueue_format(decision_id)
                self._wake.set()

        self.tasks[decision_id] = asyncio.get_running_loop().create_task(run(), name=f"{kind}-{decision_id[:8]}")

    # ------------------------------------------------------------------------------------ meeting formats
    def spawn_format(self, extensyv_id: str) -> None:
        """Queue a run (or re-run) of a non-decision format. Any worker picks it up."""
        if extensyv_id in self.tasks and not self.tasks[extensyv_id].done():
            return
        jobs.enqueue_format(extensyv_id)
        self._wake.set()

    async def _guard_format(self, extensyv_id: str) -> None:
        """Run one pass of a format. The caller re-runs once if a person wrote during the pass."""
        from ..llm.metering import current_org
        from .. import tenancy
        from ..services.formats import engine
        with session_scope() as s:
            m = s.get(Extensyv, extensyv_id)
        if m is None:
            return
        current_org.set(m.org_id)
        tenancy.current_tenant.set(m.org_id)
        try:
            await engine.run(self.rt, extensyv_id)
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001
            log.exception("format run failed for %s", extensyv_id)
            ledger.record(extensyv_id, "format_failed", "system", {"error": str(e)[:500]})
            engine.add_entry(extensyv_id, "system", "system", f"The {m.format} run stopped by an error: "
                             f"{str(e)[:200]}. The owner can start it again.", {"error": True}, actor_kind="system")
            raise
        finally:
            pool = getattr(self.rt.stations, "pool", None)
            if pool is not None:
                await asyncio.to_thread(pool.release, f"format-{extensyv_id}")

    async def _reminders(self, now: datetime | None = None) -> int:
        """Action item reminders, at most every `action_reminder_interval_seconds`."""
        interval = self.rt.settings.action_reminder_interval_seconds
        if self._last_reminders and time.monotonic() - self._last_reminders < interval:
            return 0
        self._last_reminders = time.monotonic()
        from ..services.formats import reminders
        return await asyncio.to_thread(reminders.run, now)

    async def _reap(self) -> None:
        for did in jobs.reap_expired():
            await self._orphaned(did, "The worker running this deliberation stopped.")

    async def _orphaned(self, decision_id: str, why: str) -> None:
        with session_scope() as s:
            d = s.get(Decision, decision_id)
            if not d or d.phase != "running":
                return
            d.phase, d.status = "idle", "open"
            s.add(d)
            s.commit()
            extensyv_id = d.extensyv_id
        await messages.post_system(self.rt, decision_id, f"{why} The decider or owner can resume it.",
                                   {"recovered": True})
        hub.publish({"type": "decision_updated", "decision_id": decision_id}, extensyv_id)

    async def tick(self, now: datetime | None = None) -> None:
        """Lock mandates and start Extensyvs whose start time has arrived; expire overdue decisions."""
        now = now or utcnow()
        with session_scope() as s:
            # A decision Extensyv with an empty agenda is left alone: locking or starting it would freeze or close
            # nothing, and retrying every tick would only repeat the same refusal. It stays in setup, where the
            # owner can add a decision, and the page says so.
            due = [(m.id, m.status) for m in s.exec(select(Extensyv).where(Extensyv.status.in_(["setup", "locked"]))).all()
                   if to_utc(m.start_time) <= now and extensyvs.has_agenda(s, m)]
        for extensyv_id, status in due:
            try:
                if status == "setup":
                    await extensyvs.lock_all_at_start(self.rt, extensyv_id)
                else:
                    await extensyvs.start(self.rt, extensyv_id, "system")
            except Conflict:
                continue
        await decisions.expire_overdue(self.rt, now)

    async def recover(self) -> None:
        """At startup: decisions marked running without a live job were interrupted. On SQLite (one process by
        design) every running job is dead after a restart; on PostgreSQL other workers may still own theirs."""
        if not self.rt.settings.run_worker:
            return
        single_process = not self.rt.settings.is_postgres
        for did in jobs.reap_expired(all_running=single_process):
            await self._orphaned(did, "The server restarted during deliberation.")
        with session_scope() as s:
            stuck = [d.id for d in s.exec(select(Decision).where(Decision.phase == "running")).all()]
        for did in stuck:
            if not jobs.has_active_job(did):
                await self._orphaned(did, "The server restarted during deliberation.")

    # ------------------------------------------------------------------------------------ start
    async def start_extensyv(self, extensyv_id: str, actor_id: str = "system") -> None:
        with session_scope() as s:
            extensyv = decisions.get_extensyv(s, extensyv_id)
            if extensyv.status != "locked":
                raise Conflict(f"Cannot start a space that is {extensyv.status}")
            parts = [m.user_id for m in s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id)).all()]
            title = extensyv.title
        actors = ["system"] + parts + [f"agent:{u}" for u in parts]
        channel_id = await self.rt.bus.ensure_channel(extensyv_id, title, actors) or f"local:{extensyv_id}"
        from ..services import formats
        with session_scope() as s:
            extensyv = decisions.get_extensyv(s, extensyv_id)
            extensyv.status, extensyv.channel_id = "running", channel_id
            all_decisions = s.exec(select(Decision).where(Decision.extensyv_id == extensyv_id)).all()
            if extensyv.effort_auto:  # decisions may have been added since the Extensyv was created
                extensyv.effort = formats.derive_effort(extensyv.format, [{"options": d.options} for d in all_decisions],
                                                      extensyv.format_config)
            s.add(extensyv)
            s.commit()
            open_ids = [d.id for d in all_decisions if d.status not in decisions.FINAL]
            fmt, effort = extensyv.format, extensyv.effort
        protocol = formats.uses_protocol(fmt)
        ledger.record(extensyv_id, "extensyv_started", actor_id, {"channel_id": channel_id, "bus": self.rt.bus.name,
                                                              "decisions": open_ids, "format": fmt, "effort": effort})
        hub.publish({"type": "extensyv_updated"}, extensyv_id)
        decisions._emit(extensyv_id, "extensyv_started", f"Deliberation started: {title}",
                        f"{len(open_ids)} decision(s) on the agenda." if protocol else
                        f"{formats.get(fmt).label}: the agents are preparing.", f"/extensyvs/{extensyv_id}/room")
        if not protocol:  # brainstorm, status, prioritization, ...: the format's own rounds, in a worker job
            self.spawn_format(extensyv_id)
            return
        for did in open_ids:
            await self.start_decision(did)
        await decisions.maybe_close(self.rt, extensyv_id)

    async def start_decision(self, decision_id: str) -> None:
        with session_scope() as s:
            d = decisions.get_decision(s, decision_id)
            extensyv = decisions.get_extensyv(s, d.extensyv_id)
            decider = s.get(User, d.decider_id)
            title, thread, channel = d.title, d.thread_ref, extensyv.channel_id
            text = (f"DECISION: {d.title}\n{d.description}\nDecider: {decider.name if decider else d.decider_id}\n"
                    "Options:\n" + "\n".join(f"  - {o['label']}" for o in d.options))
        if thread is None:
            ref = await self.rt.bus.ensure_thread(d.extensyv_id, channel, title, text)
            if ref:
                with session_scope() as s:
                    d = decisions.get_decision(s, decision_id)
                    d.thread_ref = ref
                    s.add(d)
                    s.commit()
        await messages.post_system(self.rt, decision_id, f"Deliberation begins: {title}.", {"started": True})
        self.spawn(decision_id)

    def spawn(self, decision_id: str) -> None:
        """Queue an iteration. Any worker (this process, if RUN_WORKER) picks it up."""
        if decision_id in self.tasks and not self.tasks[decision_id].done():
            return
        jobs.enqueue_iteration(decision_id)
        self._wake.set()

    # ------------------------------------------------------------------------------------ one iteration
    async def _guard(self, decision_id: str) -> None:
        from ..llm.metering import current_org
        with session_scope() as s:
            d = s.get(Decision, decision_id)
            m = s.get(Extensyv, d.extensyv_id) if d else None
        current_org.set(m.org_id if m else None)  # LLM calls in this task count against this organization
        from .. import tenancy
        tenancy.current_tenant.set(m.org_id if m else None)  # and every query in it is RLS-scoped to it
        try:
            await self._run_and_release(decision_id)
        except Halted:
            with session_scope() as s:
                d = s.get(Decision, decision_id)
                extensyv_id, status = d.extensyv_id, d.status
            ledger.record(extensyv_id, "iteration_halted", "system", {"status": status}, decision_id)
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
                extensyv_id = d.extensyv_id
            ledger.record(extensyv_id, "iteration_failed", "system", {"error": str(e)[:500]}, decision_id)
            await messages.post_system(self.rt, decision_id,
                                       f"Deliberation stopped by an error: {str(e)[:200]}. "
                                       "The decider or owner can resume it.", {"error": True})
            hub.publish({"type": "decision_updated", "decision_id": decision_id}, extensyv_id)

    async def _run_and_release(self, decision_id: str) -> None:
        """One iteration; afterwards the advocates' harness processes are released (their sessions persist)."""
        try:
            await self.run_iteration(decision_id)
        finally:
            pool = getattr(self.rt.stations, "pool", None)
            if pool is not None:
                await asyncio.to_thread(pool.release, decision_id)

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
            extensyv_id, iteration = d.extensyv_id, d.iteration
        ledger.record(extensyv_id, "iteration_started", "system", {"iteration": iteration}, decision_id)
        hub.publish({"type": "decision_updated", "decision_id": decision_id}, extensyv_id)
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
                                       content=out.position, meta=_with_trace(out, ctx, "proposal", u))
            await self._pause()

        # ---- incident format: R0 + R1, then straight to the card
        if ctx.format == "incident":
            await messages.post_system(rt, decision_id, "Incident mode: the evidence, objection and revision rounds "
                                       "are skipped.", {"skipped_rounds": [int(Round.EVIDENCE), int(Round.OBJECTION),
                                                                           int(Round.REVISION)]})
            await self._checkpoint(decision_id)
            conv = await self._converge(decision_id, int(rnd), "incident")
            await self._finish(decision_id, extensyv_id, iteration, conv)
            return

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
                                           content="\n".join(lines), meta=_with_trace(ev, ctx, "evidence", u))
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
                                           content=ob.objection, meta=_with_trace(ob, ctx, "objection", u))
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
                meta = _with_trace(out, ctx, "proposal", ctx.decider_id)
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
                                       content=out.position, meta=_with_trace(out, ctx, "proposal", u))
            await self._pause()

        # ---- final convergence check, then either another pass or the card
        await self._checkpoint(decision_id)
        conv = await self._converge(decision_id, int(rnd), "final")
        if self._should_redeliberate(decision_id, conv, iteration):
            await messages.post_system(
                rt, decision_id,
                f"The room is still split (similarity {conv.score:.2f}) and positions moved this pass, so another "
                "pass runs before anyone is asked to decide.",
                {"redeliberate": True, "iteration": iteration, "score": conv.score}, kind="convergence", round=int(rnd))
            ledger.record(extensyv_id, "iteration_reopened", "system",
                          {"iteration": iteration, "score": conv.score, "reason": "split and still moving"}, decision_id)
            self._more_iteration.add(decision_id)
            hub.publish({"type": "decision_updated", "decision_id": decision_id}, extensyv_id)
            return
        await self._finish(decision_id, extensyv_id, iteration, conv)

    def _should_redeliberate(self, decision_id: str, conv: ConvergenceOutput, iteration: int) -> bool:
        """Whether another pass could change anything.

        Three conditions, all necessary: the room is split; the last pass actually moved somebody's ranking; and
        the iteration ceiling has room. The middle one is what keeps this from burning passes on a room that has
        settled into a stable disagreement -- repeating an iteration whose rankings did not budge tells the decider
        nothing new, and the honest answer there is the split card, not another round.
        """
        st = self.rt.settings
        if conv.converged or not st.auto_redeliberate or iteration >= st.max_iterations:
            return False
        ctx = self._ctx(decision_id)
        checks = [m for m in ctx.messages if m.kind == "convergence" and m.iteration == ctx.iteration]
        if len(checks) < 2:
            return False  # only the check just posted: nothing earlier in this pass to compare against
        before = (checks[-2].meta.get("convergence") or {}).get("top_choices") or {}
        after = conv.top_choices or {}
        return any(before.get(u) != after.get(u) for u in set(before) | set(after))


    async def _finish(self, decision_id: str, extensyv_id: str, iteration: int, conv: ConvergenceOutput) -> None:
        """End of an iteration: recommend a live conversation when the room needs one, then the card."""
        await self._checkpoint(decision_id)
        try:
            await live.maybe_recommend(self.rt, self._ctx(decision_id), conv)
        except Exception:  # noqa: BLE001 - a recommendation must never cost the decider their card
            log.exception("live conversation check failed for %s", decision_id)
        await self._checkpoint(decision_id)
        card = await cards.create_card(self.rt, decision_id, conv)
        ledger.record(extensyv_id, "iteration_completed", "system",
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
