"""The engine every non-decision format runs on: loads the FormatContext, runs one station per agent concurrently,
stores contributions as FormatEntry rows (public, private or sealed), proposes action items and saves the outcome.
A format module is `async def run(engine)`; the orchestrator calls `run(rt, extensyv_id)` from a worker job."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, select

from pydantic import BaseModel

from ...agents.base import MandateView
from ...agents.format_context import FormatContext
from ...db import session_scope
from ...events import hub
from ...models import ActionItem, FormatEntry, LedgerEvent, Mandate, Extensyv, User
from ...util import iso, utcnow
from .. import actions, ledger

if TYPE_CHECKING:  # pragma: no cover
    from ...runtime import Runtime

log = logging.getLogger("extensyv.formats")
OPEN = ("open", "in_progress")


def entry_out(e: FormatEntry, names: dict[str, str] | None = None) -> dict[str, Any]:
    names = names or {}
    return {"id": e.id, "extensyv_id": e.extensyv_id, "user_id": e.user_id,
            "name": "Extensyv" if e.actor_kind == "system" else names.get(e.user_id, e.user_id),
            "actor_kind": e.actor_kind, "round": e.round, "kind": e.kind, "content": e.content, "payload": e.payload,
            "visibility": e.visibility, "created_at": iso(e.created_at)}


def has_content(out: Any) -> bool:
    """Whether a station output says anything at all.

    A station can come back clean and empty: a critique with no items, a retro with no themes. Only lists, dicts
    and strings count as content, so a model whose fields are all empty carries nothing whatever its booleans and
    numbers say.
    """
    if isinstance(out, BaseModel):
        return any(has_content(getattr(out, f)) for f in type(out).model_fields)
    if isinstance(out, (list, tuple, set, dict)):
        return bool(out)
    if isinstance(out, str):
        return bool(out.strip())
    return False


def list_entries(s: Session, extensyv_id: str, viewer_id: str | None = None, kinds: tuple[str, ...] = ()) -> list[FormatEntry]:
    """Entries a viewer may see: public ones, plus their own private entries. Sealed entries are hidden from all."""
    q = select(FormatEntry).where(FormatEntry.extensyv_id == extensyv_id)
    if kinds:
        q = q.where(FormatEntry.kind.in_(kinds))
    rows = s.exec(q.order_by(FormatEntry.created_at)).all()
    return [e for e in rows if e.visibility == "public" or (e.visibility == "private" and viewer_id
                                                            and e.user_id == viewer_id)]


def add_entry(extensyv_id: str, user_id: str, kind: str, content: str = "", payload: dict | None = None, *,
              actor_kind: str = "agent", round: int = 0, visibility: str = "public") -> FormatEntry:
    with session_scope() as s:
        org_id = s.exec(select(Extensyv.org_id).where(Extensyv.id == extensyv_id)).first() or ""
        e = FormatEntry(org_id=org_id, extensyv_id=extensyv_id, user_id=user_id, actor_kind=actor_kind, round=round,
                        kind=kind, content=content[:8000], payload=payload or {}, visibility=visibility)
        s.add(e)
        s.commit()
        s.refresh(e)
    event = {"type": "format_updated", "entry_id": e.id, "kind": kind, "round": round}
    if visibility == "public":
        hub.publish(event, extensyv_id)
    elif visibility == "private":
        hub.publish(event, extensyv_id, {user_id})
    return e


# ----------------------------------------------------------------------------------------------- context
def _inputs(s: Session, extensyv: Extensyv, user_ids: list[str], entries: list[FormatEntry]) -> dict[str, dict]:
    """What each principal's agent may draw on: their own posted updates, their open action items, their recent
    activity (counts only) and check-in answers when the people workstream provides them."""
    now = utcnow()
    audience = set(user_ids)
    out: dict[str, dict] = {}
    items = s.exec(select(ActionItem).where(ActionItem.org_id == extensyv.org_id,
                                            ActionItem.owner_id.in_(user_ids or [""]))).all()
    extensyv_ids = {i.extensyv_id for i in items}
    members: dict[str, set[str]] = {}
    for mid, uid in s.exec(select(Mandate.extensyv_id, Mandate.user_id).where(Mandate.extensyv_id.in_(extensyv_ids or {""}))):
        members.setdefault(mid, set()).add(uid)
    since = now - timedelta(days=7)
    events = s.exec(select(LedgerEvent.actor_id, LedgerEvent.event_type).where(
        LedgerEvent.org_id == extensyv.org_id, LedgerEvent.created_at >= since)).all()
    for uid in user_ids:
        mine = [i for i in items if i.owner_id == uid and not i.meta.get("proposed")]
        # titles only from Extensyvs everyone here takes part in; elsewhere just a count (no cross-Extensyv leaks)
        shareable = [i for i in mine if i.extensyv_id == extensyv.id or audience <= members.get(i.extensyv_id, set())]
        open_items = [{"id": i.id, "title": i.title, "due_date": iso(i.due_date),
                       "overdue": bool(i.due_date and i.due_date < now)} for i in shareable if i.status in OPEN]
        done = [i.title for i in shareable if i.status == "done" and i.completed_at and i.completed_at >= since]
        acts = [t for a, t in events if a in (uid, f"agent:{uid}")]
        out[uid] = {
            "updates": [{"text": e.payload.get("text", e.content), "blockers": e.payload.get("blockers", []),
                         "at": iso(e.created_at)} for e in entries
                        if e.kind == "update" and e.user_id == uid and e.actor_kind == "human"][-3:],
            "open_items": open_items,
            "other_open_items": sum(1 for i in mine if i.status in OPEN) - len(open_items),
            "recently_done": done[:5],
            "activity": {"days": 7, "events": len(acts), "kinds": sorted(set(acts))[:10]},
            "checkins": _checkins(s, extensyv.org_id, uid),
        }
    return out


def _checkins(s: Session, org_id: str, user_id: str) -> list[dict]:
    """Recent check-in answers, if the people workstream's CheckIn model exists (soft dependency)."""
    try:
        from ...models import people as people_models
        model = getattr(people_models, "CheckIn", None)
        if model is None or not hasattr(model, "user_id"):
            return []
        q = select(model).where(model.user_id == user_id)
        if hasattr(model, "org_id"):
            q = q.where(model.org_id == org_id)
        if hasattr(model, "created_at"):
            q = q.order_by(model.created_at.desc())
        rows = s.exec(q.limit(3)).all()
        return [{"answers": getattr(r, "answers", None) or getattr(r, "summary", None) or getattr(r, "text", None),
                 "at": iso(getattr(r, "created_at", None))} for r in rows]
    except Exception:  # noqa: BLE001 - another workstream's model; never let it break a format
        log.debug("check-ins unavailable", exc_info=True)
        return []


def load_context(s: Session, extensyv_id: str, rt: "Runtime | None" = None) -> FormatContext:
    extensyv = s.get(Extensyv, extensyv_id)
    mandates = s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id).order_by(Mandate.created_at)).all()
    users = {u.id: u for u in s.exec(select(User).where(User.id.in_([m.user_id for m in mandates]))).all()}
    names = {uid: u.name for uid, u in users.items()}
    config = extensyv.format_config or {}
    decider = config.get("decider_id") if config.get("decider_id") in {m.user_id for m in mandates} else extensyv.owner_id
    views = {m.user_id: MandateView(
        user_id=m.user_id, name=names.get(m.user_id, m.user_id),
        authority="decider" if m.user_id == decider else
        ("consulted" if m.authority_level == "decider" else m.authority_level),
        preferences=m.preferences or {}, rules=list(m.rules or []),
        escalation_thresholds=m.escalation_thresholds or {}, agent_state=m.agent_state, agent_model=m.agent_model_id) for m in mandates}
    rows = s.exec(select(FormatEntry).where(FormatEntry.extensyv_id == extensyv_id).order_by(FormatEntry.created_at)).all()
    public = [{"id": e.id, "user_id": e.user_id, "actor_kind": e.actor_kind, "round": e.round, "kind": e.kind,
               "content": e.content, "payload": e.payload} for e in rows if e.visibility == "public"]
    return FormatContext(
        extensyv_id=extensyv.id, org_id=extensyv.org_id, title=extensyv.title, objective=extensyv.objective,
        agenda=list(extensyv.agenda or []), format=extensyv.format, effort=extensyv.effort, config=config,
        owner_id=extensyv.owner_id, decider_id=decider, mandates=views, names=names, entries=public,
        inputs=_inputs(s, extensyv, [m.user_id for m in mandates], list(rows)),
        llm=rt.llm if rt else None, settings=rt.settings if rt else None)


def advocates(ctx: FormatContext) -> list[str]:
    """Agents that take part: not informed-only, not frozen. The decider's agent speaks last."""
    ids = [uid for uid, m in ctx.mandates.items() if m.authority != "informed" and m.agent_state == "active"]
    return sorted(ids, key=lambda u: u == ctx.decider_id)


# ----------------------------------------------------------------------------------------------- engine
class Engine:
    def __init__(self, rt: "Runtime", extensyv_id: str):
        self.rt, self.extensyv_id = rt, extensyv_id

    def ctx(self) -> FormatContext:
        with session_scope() as s:
            return load_context(s, self.extensyv_id, self.rt)

    def station(self, name: str):  # noqa: ANN201
        return self.rt.stations.formats[name]

    def system(self, text: str, payload: dict | None = None, round: int = 0) -> FormatEntry:
        return add_entry(self.extensyv_id, "system", "system", text, payload, actor_kind="system", round=round)

    async def each(self, ctx: FormatContext, users: list[str],
                   make: Callable[[str], Awaitable[Any]]) -> dict[str, Any]:
        """One station call per agent, concurrently. A failing agent abstains and the room is told; so does one
        that comes back with nothing, which is otherwise silence the room cannot read."""
        results = await asyncio.gather(*(make(u) for u in users), return_exceptions=True)
        out: dict[str, Any] = {}
        for u, r in zip(users, results):
            if isinstance(r, asyncio.CancelledError):
                raise r
            if isinstance(r, Exception):
                log.warning("format station failed for %s: %s", u, r)
                self.system(f"{ctx.name(u)}'s agent could not respond ({str(r)[:120]}) and abstains.", {"abstain": u})
                continue
            out[u] = r
            if not has_content(r):
                # A clean, empty answer is not a failure, but it is invisible: the caller writes no entry for it,
                # so a room reading the feed sees nothing and cannot tell it from an agent that stopped working.
                log.info("format station returned nothing for %s", u)
                self.system(f"{ctx.name(u)}'s agent had nothing to add.", {"empty": u})
        return out

    async def pause(self) -> None:
        if self.rt.settings.step_delay_seconds > 0:
            await asyncio.sleep(self.rt.settings.step_delay_seconds)

    def reveal(self, kind: str, round: int) -> int:
        with session_scope() as s:
            rows = s.exec(select(FormatEntry).where(FormatEntry.extensyv_id == self.extensyv_id, FormatEntry.kind == kind,
                                                    FormatEntry.round == round,
                                                    FormatEntry.visibility == "sealed")).all()
            for e in rows:
                e.visibility = "public"
                s.add(e)
            s.commit()
        hub.publish({"type": "format_updated", "kind": kind, "round": round, "revealed": len(rows)}, self.extensyv_id)
        return len(rows)

    def propose_actions(self, items: list[dict], created_by: str = "system") -> list[str]:
        """Proposed action items (they wait for a human to accept). Skips titles this Extensyv already has."""
        created: list[str] = []
        with session_scope() as s:
            existing = {t.strip().lower() for t in s.exec(select(ActionItem.title).where(
                ActionItem.extensyv_id == self.extensyv_id)).all()}
            valid = set(s.exec(select(Mandate.user_id).where(Mandate.extensyv_id == self.extensyv_id)).all())
            for it in items:
                title = str(it.get("title", "")).strip()
                if not title or title.lower() in existing:
                    continue
                days = it.get("due_in_days")
                due = utcnow() + timedelta(days=int(days)) if isinstance(days, int) else None
                item = actions.create(s, extensyv_id=self.extensyv_id, title=title, created_by=created_by,
                                      detail=str(it.get("detail", "")), owner_id=it.get("owner_id") if
                                      it.get("owner_id") in valid else None, due_date=due, source="agent",
                                      proposed=True, meta={"format": it.get("format")} if it.get("format") else None)
                existing.add(title.lower())
                created.append(item.id)
        return created


async def run(rt: "Runtime", extensyv_id: str) -> None:
    """Run (or re-run) the Extensyv's format to its outcome. Called from a worker job."""
    from . import runner
    with session_scope() as s:
        extensyv = s.get(Extensyv, extensyv_id)
        if extensyv is None or extensyv.status != "running":
            return
        fmt = extensyv.format
    ledger.record(extensyv_id, "format_started", "system", {"format": fmt})
    hub.publish({"type": "format_updated", "state": "running"}, extensyv_id)
    await runner(fmt)(Engine(rt, extensyv_id))
    ledger.record(extensyv_id, "format_completed", "system", {"format": fmt})
