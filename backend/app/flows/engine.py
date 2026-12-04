"""The flow engine: propose a flow when a decision or an outcome is final, run its steps in order, hold what a person must
keep for themselves, and record each move in the ledger with the hash of the event that authorized the flow.
Life of a flow
  proposing   a hook inserted the row (decision_closed / outcome_approved). The scheduler builds the steps.
  proposed    steps are saved. The owner or decider accepts, edits or rejects. Templates marked `auto_safe` whose
              steps touch no reserved class are accepted by the system (the ledger says so).
  active      `tick()` promotes steps whose dependencies are done, claims ready steps with a conditional update and runs them.
  blocked     a step failed or was cancelled. The owner retries, skips or cancels.
  done / cancelled / rejected
Before a software step runs it goes through `reserved.gate.check`. A hold means a person does it (`human_does`) or
approves the exact step (`human_authorizes`). The approval is tied to a hash of the filled-in parameters, so a step
that changed after it was approved is held again.
"""
from __future__ import annotations
import logging
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from .. import crypto, tenancy
from ..db import session_scope
from ..events import hub
from ..models import (
    ActionItem, Decision, Flow, FlowStep, FlowTemplate, IntegrationJob, LedgerEvent, Extensyv, Membership,
    Organization, User,
)
from ..orchestrator import constraints
from ..orchestrator.authority import AuthorityError
from ..reserved import gate, registry
from ..services import actions, hooks, ledger
from ..services.errors import Conflict, Invalid, NotFound
from ..util import iso, to_utc, utcnow
from . import kinds, render, stations, templates
from . import builtin  # noqa: E402  (after the names it reads from this module)
if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime
log = logging.getLogger("extensyv.flows")
MAX_ATTEMPTS = 5
BACKOFF_SECONDS = (30, 120, 600, 1800)
STALE_RUNNING = timedelta(minutes=10)
MAX_STEPS = 40
TERMINAL = {"done", "skipped", "cancelled", "failed"}
SATISFIED = {"done", "skipped"}
HUMAN_WAIT = {"awaiting_human", "held"}
# ----------------------------------------------------------------------------------------------- helpers
def enabled(s: Session, org_id: str) -> bool:
    org = s.get(Organization, org_id)
    return bool(org) and (org.settings or {}).get("flows_enabled", True) is not False
def _record(flow: Flow, event: str, actor: str, extra: dict[str, Any] | None = None) -> None:
    """Every flow event repeats the hash of the event that authorized the flow. No free text goes in."""
    ledger.record(flow.extensyv_id, event, actor, {"flow_id": flow.id, "anchor": flow.anchor_event_hash,
                                                 "anchor_event": flow.anchor_event_type, **(extra or {})},
                  flow.decision_id)
def _publish(flow: Flow, extra: dict[str, Any] | None = None) -> None:
    hub.publish({"type": "flow_updated", "flow_id": flow.id, **(extra or {})}, flow.extensyv_id)
def _anchor(s: Session, extensyv_id: str, event_type: str, decision_id: str | None = None) -> LedgerEvent | None:
    q = select(LedgerEvent).where(LedgerEvent.extensyv_id == extensyv_id, LedgerEvent.event_type == event_type)
    if decision_id:
        q = q.where(LedgerEvent.decision_id == decision_id)
    return s.exec(q.order_by(LedgerEvent.seq.desc()).limit(1)).first()
def _names(s: Session, ids: Iterable[str | None]) -> dict[str, str]:
    ids = {i for i in ids if i}
    return {u.id: u.name for u in s.exec(select(User).where(User.id.in_(ids))).all()} if ids else {}
def _member(s: Session, org_id: str, user_id: str | None) -> bool:
    if not user_id:
        return False
    m = s.exec(select(Membership).where(Membership.org_id == org_id, Membership.user_id == user_id,
                                        Membership.status == "active")).first()
    return m is not None and m.role != "guest"
def _role_holders(s: Session, org_id: str, role: str) -> list[str]:
    rows = s.exec(select(Membership).where(Membership.org_id == org_id, Membership.status == "active",
                                           Membership.role != "guest")).all()
    return sorted(m.user_id for m in rows if role in (m.functional_roles or []))
def _chosen_option(d: Decision | None) -> dict[str, Any]:
    if d is None:
        return {}
    return next((dict(o) for o in d.options if o.get("id") == d.chosen_option_id), {})
def scope_of(s: Session, flow: Flow, steps: list[FlowStep] | None = None) -> dict[str, Any]:
    """What placeholders can read: the decision (with the chosen option), the Extensyv, and finished steps' outputs."""
    m = s.get(Extensyv, flow.extensyv_id)
    d = s.get(Decision, flow.decision_id) if flow.decision_id else None
    option = _chosen_option(d)
    if d is None:
        kind = flow.anchor_event_type.removeprefix("outcome_") or "outcome"
        decision = {"title": m.title, "description": m.objective, "type": "outcome",
                    "option": {"label": f"{m.title} ({kind})"}}
    else:
        decision = {"title": d.title, "description": d.description, "type": d.decision_type, "option": option}
    decision["option_label"] = decision["option"].get("label", "")
    out: dict[str, Any] = {"decision": decision, "extensyv": {"title": m.title, "objective": m.objective}, "steps": {}}
    for st in steps if steps is not None else s.exec(select(FlowStep).where(FlowStep.flow_id == flow.id)).all():
        if st.status in SATISFIED:
            out["steps"][st.key] = st.output or {}
    return out
# ----------------------------------------------------------------------------------------------- requesting a flow
def _request(anchor_ref: str, extensyv_id: str, decision_id: str | None, event_type: str, event_hash: str,
             org_id: str) -> str | None:
    with session_scope() as s:
        if s.exec(select(Flow.id).where(Flow.anchor_ref == anchor_ref)).first():
            return None
        flow = Flow(org_id=org_id, extensyv_id=extensyv_id, decision_id=decision_id, anchor_ref=anchor_ref,
                    anchor_event_type=event_type, anchor_event_hash=event_hash, status="proposing")
        s.add(flow)
        try:
            s.commit()
        except IntegrityError:  # two workers saw the same event: the other one made the flow
            s.rollback()
            return None
        return flow.id
def request_for_decision(decision_id: str) -> str | None:
    """Hook `decision_closed`: insert a row and return. The scheduler does the work."""
    with session_scope() as s:
        d = s.get(Decision, decision_id)
        if d is None or d.status != "decided":
            return None
        m = s.get(Extensyv, d.extensyv_id)
        with tenancy.as_tenant(m.org_id):
            if not enabled(s, m.org_id):
                return None
        ev = _anchor(s, m.id, "decision_made", decision_id)
        if ev is None:
            return None
        org_id, extensyv_id = m.org_id, m.id
        event_hash = ev.hash
    return _request(f"decision:{decision_id}", extensyv_id, decision_id, "decision_made", event_hash, org_id)
def request_for_outcome(extensyv_id: str) -> str | None:
    """Hook `outcome_approved`."""
    with session_scope() as s:
        m = s.get(Extensyv, extensyv_id)
        if m is None or not enabled(s, m.org_id):
            return None
        ev = _anchor(s, extensyv_id, "outcome_approved")
        if ev is None:
            return None
        org_id, event_hash = m.org_id, ev.hash
    return _request(f"outcome:{extensyv_id}", extensyv_id, None, "outcome_approved", event_hash, org_id)
# ----------------------------------------------------------------------------------------------- proposing
def _resolve_owner(s: Session, org_id: str, alias: str, m: Extensyv, d: Decision | None) -> tuple[str, str | None]:
    """(user id, role) for a step owner. A role with no holder falls back to the Extensyv owner, and keeps the role so
    anyone who later holds it can act."""
    alias = alias or "owner"
    if alias == "decider":
        return (d.decider_id if d else m.owner_id), None
    if alias.startswith("role:"):
        role = alias[5:]
        holders = _role_holders(s, org_id, role)
        return (holders[0] if holders else m.owner_id), role
    if alias in ("owner", "participants"):
        return m.owner_id, None
    return (alias if _member(s, org_id, alias) else m.owner_id), None
def _instantiate(s: Session, flow: Flow, steps: list[dict], scope: dict[str, Any], m: Extensyv,
                 d: Decision | None) -> list[dict[str, Any]]:
    out = []
    for spec in steps:
        spec = dict(spec)
        params = render.render(spec.get("params") or {}, scope, only=("decision", "extensyv"))
        owner_id, role = _resolve_owner(s, flow.org_id, str(spec.get("owner") or "owner"), m, d)
        if role and "role" not in params:
            params["role"] = role
        out.append({**spec, "title": render.render(spec.get("title") or spec["key"], scope, only=("decision", "extensyv")),
                    "params": params, "owner_id": owner_id})
    return out
def _apply_change(steps: list[dict], change: stations.FlowChange, allowed: set[str]) -> list[dict]:
    """Add and remove steps the proposer asked for. Raises ValueError when the result would be invalid."""
    keys = {s["key"] for s in steps}
    locked = {s["key"] for s in steps if s.get("locked")}
    result = [dict(s) for s in steps]
    for k in change.remove:
        if k not in keys:
            raise ValueError(f"cannot remove unknown step {k!r}")
        if k in locked:
            raise ValueError(f"step {k!r} is locked")
    for k in change.remove:
        gone = next(s for s in result if s["key"] == k)
        result = [s for s in result if s["key"] != k]
        for s in result:  # keep the graph connected: dependents inherit what the removed step waited for
            if k in (s.get("depends_on") or []):
                s["depends_on"] = list(dict.fromkeys([d for d in s["depends_on"] if d != k] + (gone.get("depends_on") or [])))
    for a in change.add:
        if a.kind not in allowed:
            raise ValueError(f"unknown step kind {a.kind!r}")
        if a.key in {s["key"] for s in result}:
            raise ValueError(f"step key {a.key!r} already exists")
        params = dict(a.params)
        if kinds.KINDS[a.kind].human and params.get("reserved_class") is not None:
            c = registry.get(params["reserved_class"])
            if c is None or c.floor:
                # The proposer named a reserved action that does not exist. The step stays as plain human work:
                # an invented class never reaches the gate, and one wrong word should not cost the whole plan.
                params.pop("reserved_class")
        result.append({"key": a.key, "kind": a.kind, "title": a.title, "params": params,
                       "depends_on": list(a.depends_on), "owner": a.owner, "due_days": a.due_days, "locked": False})
    if len(result) > MAX_STEPS:
        raise ValueError("too many steps")
    known = {s["key"] for s in result}
    for s in result:
        kinds.validate_step(s, known)
    kinds.check_acyclic(result)
    return result
def touches_reserved(step: dict[str, Any]) -> bool:
    p = step.get("params") or {}
    if p.get("reserved_class") or step["kind"] == "webhook" or kinds.KINDS[step["kind"]].reserved_class:
        return True
    return step["kind"] == "notify" and any(kinds.EMAIL_RE.match(str(r)) for r in p.get("to") or [])
async def build_proposal(rt: "Runtime", flow_id: str) -> str | None:
    """proposing -> proposed (or active, for an auto-accepted template). Returns the new status."""
    with session_scope() as s:
        flow = s.get(Flow, flow_id)
        if flow is None or flow.status != "proposing":
            return None
        org_id = flow.org_id
    with tenancy.as_tenant(org_id), session_scope() as s:
        flow = s.get(Flow, flow_id)
        m = s.get(Extensyv, flow.extensyv_id)
        d = s.get(Decision, flow.decision_id) if flow.decision_id else None
        option = _chosen_option(d)
        extensyv_id, decision_id = m.id, flow.decision_id
        outcome_ev = _anchor(s, m.id, "outcome_approved") if d is None else None
        kind = (outcome_ev.payload or {}).get("kind") if outcome_ev else None
        facts = {"format": m.format, "decision_type": d.decision_type if d else None, "outcome_kind": kind,
                 "title": d.title if d else m.title, "has_amount": bool(option.get("amount"))}
        org_templates = list(s.exec(select(FlowTemplate).where(FlowTemplate.org_id == org_id,
                                                               FlowTemplate.active == True)).all())  # noqa: E712
        key, name, steps, policy = templates.choose(facts, org_templates)
        scope = scope_of(s, flow, [])
        steps = _instantiate(s, flow, steps, scope, m, d)
        people = {x: n for x, n in _names(s, [m.owner_id, d.decider_id if d else None]).items()}
        brief = {"template": {"key": key, "name": name, "steps": [
                     {k: v for k, v in st.items() if k in ("key", "kind", "title", "params", "depends_on", "owner",
                                                           "due_days", "locked")} for st in steps]},
                 "decision": scope["decision"], "extensyv": scope["extensyv"], "allowed_kinds": sorted(kinds.KINDS),
                 # The classes a human step may carry. Without the list the proposer invents a name, and one
                 # invented name used to cost the whole plan.
                 "allowed_reserved_classes": sorted(c.id for c in registry.REGISTRY.values() if not c.floor),
                 "people": people}
    proposer: dict[str, Any] = {"status": "ok", "note": ""}
    from ..llm import metering
    try:
        with metering.for_org(org_id):
            change = await stations.propose_change(rt.llm, brief)
        steps2 = _apply_change(steps, change, set(kinds.KINDS))
        added = [st for st in steps2 if "owner_id" not in st]  # the proposer's steps need their owner resolved too
        if added:
            with tenancy.as_tenant(org_id), session_scope() as s:
                m = s.get(Extensyv, extensyv_id)
                d = s.get(Decision, decision_id) if decision_id else None
                done = _instantiate(s, s.get(Flow, flow_id), added, scope, m, d)
            for st, fresh in zip(added, done):
                st.update(fresh)
        steps = steps2
        proposer["note"] = change.note
    except Exception as e:  # noqa: BLE001 - abstain: the plain template stays, and the owner is told
        proposer = {"status": "abstained", "note": "", "reason": f"{type(e).__name__}: {str(e)[:200]}"}
        log.warning("flow proposer abstained for %s: %s", flow_id, e)
    try:
        known = {s_["key"] for s_ in steps}
        for st in steps:
            kinds.validate_step(st, known)
        kinds.check_acyclic(steps)
    except ValueError as e:  # a broken template (an organization's own) cannot be proposed
        with tenancy.as_tenant(org_id), session_scope() as s:
            flow = s.get(Flow, flow_id)
            flow.status, flow.meta = "rejected", {**flow.meta, "error": str(e)[:300]}
            flow.updated_at = utcnow()
            s.add(flow)
            s.commit()
            _record(flow, "flow_rejected", "system", {"reason": "invalid_template", "template": key})
        return "rejected"
    auto = policy == "auto_safe" and not any(touches_reserved(st) for st in steps)
    with tenancy.as_tenant(org_id), session_scope() as s:
        flow = s.get(Flow, flow_id)
        if flow.status != "proposing":
            return None
        for st in steps:
            s.add(FlowStep(org_id=org_id, flow_id=flow_id, extensyv_id=flow.extensyv_id, key=st["key"], kind=st["kind"],
                           title=str(st.get("title") or st["key"])[:300],
                           params={**(st.get("params") or {}), "due_days": st.get("due_days", 7)},
                           depends_on=list(st.get("depends_on") or []), owner_id=st.get("owner_id"),
                           locked=bool(st.get("locked")), status="pending"))
        flow.template_key, flow.title = key, name
        flow.status = "proposed"
        flow.meta = {**flow.meta, "proposer": proposer, "policy": policy}
        flow.updated_at = utcnow()
        s.add(flow)
        s.commit()
        s.refresh(flow)
        _record(flow, "flow_proposed", "system", {"template": key, "steps": len(steps), "proposer": proposer["status"]})
        if proposer["status"] == "abstained":
            _record(flow, "flow_proposer_abstained", "system", {})
    _publish(flow)
    hooks.emit("flow_proposed", flow_id=flow_id)
    if auto:
        accept(flow_id, "system:auto", auto=True)
        return "active"
    return "proposed"
# ----------------------------------------------------------------------------------------------- people decide about flows
def _can_steer(s: Session, flow: Flow, user_id: str) -> bool:
    """The Extensyv owner, or the decider of the decision the flow follows."""
    m = s.get(Extensyv, flow.extensyv_id)
    d = s.get(Decision, flow.decision_id) if flow.decision_id else None
    return user_id == m.owner_id or (d is not None and user_id == d.decider_id)
def _require_steer(s: Session, flow: Flow, user_id: str, action: str) -> None:
    if not _can_steer(s, flow, user_id):
        raise AuthorityError(user_id, action, "only the owner or the decider of this space can do that")
def get_flow(s: Session, flow_id: str) -> Flow:
    f = s.get(Flow, flow_id)
    if f is None:
        raise NotFound("Flow not found")
    return f
def accept(flow_id: str, actor_id: str, *, auto: bool = False) -> Flow:
    with session_scope() as s:
        flow = get_flow(s, flow_id)
        with tenancy.as_tenant(flow.org_id):
            if not auto:
                _require_steer(s, flow, actor_id, "accept_flow")
            if flow.status != "proposed":
                raise Conflict(f"This flow is {flow.status}")
            flow.status, flow.accepted_by, flow.accepted_at, flow.updated_at = "active", actor_id, utcnow(), utcnow()
            s.add(flow)
            s.commit()
            s.refresh(flow)
            _record(flow, "flow_accepted", actor_id, {"auto": auto})
    _publish(flow)
    hooks.emit("flow_accepted", flow_id=flow_id)
    return flow
def reject(flow_id: str, actor_id: str) -> Flow:
    with session_scope() as s:
        flow = get_flow(s, flow_id)
        _require_steer(s, flow, actor_id, "reject_flow")
        if flow.status != "proposed":
            raise Conflict(f"This flow is {flow.status}")
        flow.status, flow.updated_at = "rejected", utcnow()
        s.add(flow)
        s.commit()
        s.refresh(flow)
        _record(flow, "flow_rejected", actor_id, {})
    _publish(flow)
    return flow
def cancel(flow_id: str, actor_id: str) -> Flow:
    with session_scope() as s:
        flow = get_flow(s, flow_id)
        _require_steer(s, flow, actor_id, "cancel_flow")
        if flow.status in ("done", "cancelled", "rejected"):
            raise Conflict(f"This flow is {flow.status}")
        for st in s.exec(select(FlowStep).where(FlowStep.flow_id == flow_id)).all():
            if st.status not in TERMINAL:
                st.status, st.finished_at, st.updated_at = "cancelled", utcnow(), utcnow()
                s.add(st)
        flow.status, flow.updated_at, flow.completed_at = "cancelled", utcnow(), utcnow()
        s.add(flow)
        s.commit()
        s.refresh(flow)
        _record(flow, "flow_cancelled", actor_id, {})
    _publish(flow)
    return flow
def edit_step(flow_id: str, step_id: str, actor_id: str, *, title: str | None = None, owner_id: str | None = None,
              due_days: float | None = None, remove: bool = False) -> FlowStep | None:
    """Change a proposed flow before it starts. Locked steps cannot be removed, and a removed step's dependents
    inherit what it waited for."""
    with session_scope() as s:
        flow = get_flow(s, flow_id)
        _require_steer(s, flow, actor_id, "edit_flow")
        if flow.status != "proposed":
            raise Conflict("Only a proposed flow can be edited")
        st = s.get(FlowStep, step_id)
        if st is None or st.flow_id != flow_id:
            raise NotFound("Step not found")
        if remove:
            if st.locked:
                raise Conflict("This step is locked and cannot be removed")
            for other in s.exec(select(FlowStep).where(FlowStep.flow_id == flow_id)).all():
                if st.key in other.depends_on:
                    other.depends_on = list(dict.fromkeys([d for d in other.depends_on if d != st.key] + st.depends_on))
                    s.add(other)
            s.delete(st)
            s.commit()
            _record(flow, "flow_step_removed", actor_id, {"step_id": step_id, "key": st.key})
            return None
        if title is not None:
            if not title.strip():
                raise Invalid("A step needs a title")
            st.title = title.strip()[:300]
        if owner_id is not None:
            if not _member(s, flow.org_id, owner_id):
                raise Invalid("The owner of a step must be a member of the organization")
            st.owner_id = owner_id
        if due_days is not None:
            if not 0 <= due_days <= 365:
                raise Invalid("due_days must be between 0 and 365")
            st.params = {**st.params, "due_days": due_days}
        st.updated_at = utcnow()
        s.add(st)
        s.commit()
        s.refresh(st)
        _record(flow, "flow_step_edited", actor_id, {"step_id": step_id, "key": st.key})
        return st
# ----------------------------------------------------------------------------------------------- running
def _deps_state(st: FlowStep, by_key: dict[str, FlowStep]) -> str:
    """ready | pending | blocked"""
    states = [by_key[k].status for k in st.depends_on if k in by_key]
    if any(x in ("failed", "cancelled") for x in states):
        return "blocked"
    return "ready" if all(x in SATISFIED for x in states) else "pending"
def _promote(now: datetime) -> int:
    n = 0
    with session_scope() as s:
        flows = s.exec(select(Flow).where(Flow.status == "active")).all()
        for flow in flows:
            steps = s.exec(select(FlowStep).where(FlowStep.flow_id == flow.id)).all()
            by_key = {x.key: x for x in steps}
            for st in steps:
                if st.status == "pending" and _deps_state(st, by_key) == "ready":
                    st.status, st.run_after, st.updated_at = "ready", now, utcnow()
                    s.add(st)
                    n += 1
        s.commit()
    return n
def _wake(now: datetime) -> int:
    n = 0
    with session_scope() as s:
        for st in s.exec(select(FlowStep).where(FlowStep.status == "waiting")).all():
            wake = st.wake or {}
            result: tuple[str, dict, str | None] | None = None
            if wake.get("at"):
                if to_utc(datetime.fromisoformat(wake["at"].replace("Z", "+00:00"))) <= now:
                    result = ("done", {**st.output, "woke_at": iso(now)}, None)
            elif wake.get("job_id"):
                job = s.get(IntegrationJob, wake["job_id"])
                if job is None or job.status in ("failed", "skipped"):
                    reason = (job.last_error if job else "the booking job disappeared") or "the job did not run"
                    result = ("failed", st.output, f"Not booked: {reason}"[:500])
                elif job.status == "done":
                    result = ("done", {**st.output, **(job.result or {})}, None)
            if result is None:
                continue
            status, output, err = result
            st.status, st.output, st.last_error, st.wake = status, output, err, {}
            st.finished_at, st.updated_at = utcnow(), utcnow()
            s.add(st)
            flow = s.get(Flow, st.flow_id)
            with tenancy.as_tenant(flow.org_id):
                s.commit()
                _record(flow, "flow_step_done" if status == "done" else "flow_step_failed", "system",
                        {"step_id": st.id, "key": st.key, "kind": st.kind})
            n += 1
        s.commit()
    return n
def _claim(step_id: str, now: datetime) -> bool:
    with session_scope() as s:
        got = s.execute(update(FlowStep).where(FlowStep.id == step_id, FlowStep.status == "ready")
                        .values(status="running", attempts=FlowStep.attempts + 1, started_at=now,
                                updated_at=utcnow())).rowcount
        s.commit()
    return bool(got)
def _release_stale(now: datetime) -> None:
    with session_scope() as s:
        for st in s.exec(select(FlowStep).where(FlowStep.status == "running")).all():
            if to_utc(st.updated_at) < now - STALE_RUNNING:
                st.status, st.updated_at = "ready", utcnow()
                s.add(st)
        s.commit()
def _step_text(title: str, params: dict[str, Any]) -> str:
    parts = [title] + [str(v) for k, v in params.items() if isinstance(v, (str, int, float)) and k not in
                       ("due_days", "reserved_class")]
    return " | ".join(parts)[:1500]
def _approvers(s: Session, result: gate.GateResult, st: FlowStep, owner_id: str) -> list[str]:
    personal = sorted({m.user_id for m in result.matches if m.user_id})
    if personal:
        return personal
    return sorted({st.owner_id or owner_id, owner_id})
async def execute_step(rt: "Runtime", step_id: str, now: datetime | None = None) -> str:
    """Run one claimed step. Returns its new status."""
    now = to_utc(now or utcnow())
    with session_scope() as s:
        st = s.get(FlowStep, step_id)
        flow = s.get(Flow, st.flow_id)
        org_id = flow.org_id
    with tenancy.as_tenant(org_id):
        return await _execute(rt, step_id, now)
async def _execute(rt: "Runtime", step_id: str, now: datetime) -> str:
    with session_scope() as s:
        st = s.get(FlowStep, step_id)
        flow = s.get(Flow, st.flow_id)
        m = s.get(Extensyv, flow.extensyv_id)
        steps = s.exec(select(FlowStep).where(FlowStep.flow_id == flow.id)).all()
        scope = scope_of(s, flow, steps)
        org_id, extensyv_owner, constraint_list = flow.org_id, m.owner_id, constraints.parse(m.constraints)
        raw_params, raw_title, kind, key, owner_id = dict(st.params), st.title, st.kind, st.key, st.owner_id
        approval = (st.hold or {}).get("approval")
        attempts = st.attempts
        flow_snapshot = (flow.id, flow.extensyv_id, flow.decision_id)
    def fail(msg: str, *, retry: bool = False) -> str:
        return _finish(step_id, "failed", error=msg, retry=retry, attempts=attempts, now=now)
    try:
        params = render.render(raw_params, scope)
        title = str(render.render(raw_title, scope))
    except render.Unresolved as e:
        return fail(str(e))
    owner_for_gate = [extensyv_owner] + ([owner_id] if owner_id and owner_id != extensyv_owner else [])
    k = kinds.KINDS[kind]
    outside: list[str] = []
    if kind == "notify":
        _, outside = kinds.external_recipients(org_id, flow_snapshot[1], extensyv_owner, flow_snapshot[2], params)
    capability = kinds.capability_for(kind, params, has_outside_recipients=bool(outside))
    phash = kinds.params_hash(kind, {"title": title, "params": params, "owner": owner_id})
    from ..llm import metering
    with metering.for_org(org_id):  # the judge of rules in words is a model call: it counts against the organization
        result = await gate.check(capability, org_id=org_id, user_ids=owner_for_gate, context=_step_text(title, params),
                                  llm=rt.llm)
    held_info: dict[str, Any] = {}
    if result.status == gate.DENIED:
        return fail("Software may never do this: " + "; ".join(x.reason for x in result.matches))
    if result.status == gate.HELD:
        with session_scope() as s:
            st = s.get(FlowStep, step_id)
            approvers = _approvers(s, result, st, extensyv_owner)
        held_info = {"classes": list(result.classes), "modes": list(result.modes),
                     "matches": [x.out() for x in result.matches], "approvers": approvers, "params_hash": phash,
                     "human": k.human, "capability": capability}
        if k.human:  # a person does it: there is nothing for them to approve for software
            held_info["modes"] = [registry.HUMAN_DOES]
        approved = approval and approval.get("params_hash") == phash and registry.HUMAN_AUTHORIZES in result.modes
        if approved:
            held_info["approval"] = approval
        elif not k.human:
            return _hold(step_id, held_info, now, title)
        else:  # a person does this one anyway: record that the gate named it, then give them the task
            with session_scope() as s:
                _record(s.get(Flow, flow_snapshot[0]), "flow_step_held", "system",
                        {"step_id": step_id, "key": key, "classes": held_info["classes"], "modes": ["human_does"],
                         "approvers": held_info["approvers"]})
    # constraints written by the owner apply to what a step carries
    option = {key_: params[key_] for key_ in ("amount", "term_months") if isinstance(params.get(key_), (int, float))}
    if option:
        violations = [v for v in constraints.check_option(constraint_list, {"id": key, "label": title, **option})]
        if violations:
            return fail("Blocked by an owner constraint: " + "; ".join(v.reason for v in violations))
    with session_scope() as s:
        flow = s.get(Flow, flow_snapshot[0])
        _record(flow, "flow_step_started", "system", {"step_id": step_id, "key": key, "kind": kind, "attempt": attempts})
    h = kinds.Handle(rt=rt, org_id=org_id, flow_id=flow_snapshot[0], step_id=step_id, key=key, kind=kind, title=title,
                     params=params, owner_id=owner_id, extensyv_id=flow_snapshot[1], extensyv_owner_id=extensyv_owner,
                     decision_id=flow_snapshot[2], scope=scope, now=now, hold=held_info)
    try:
        out = await k.handler(h)
    except Exception as e:  # noqa: BLE001 - a bug or an outage in one step must not stop the flow engine
        log.exception("flow step %s (%s) crashed", step_id, kind)
        return fail(f"{type(e).__name__}: {str(e)[:300]}", retry=True)
    return _finish(step_id, out.status, output=out.output, error=out.error, retry=out.retry, attempts=attempts,
                   now=now, wake=out.wake, due_at=out.due_at, hold=held_info, title=title)
def _hold(step_id: str, info: dict[str, Any], now: datetime, title: str) -> str:
    with session_scope() as s:
        st = s.get(FlowStep, step_id)
        flow = s.get(Flow, st.flow_id)
        st.status, st.hold, st.title, st.updated_at = "held", info, title, utcnow()
        s.add(st)
        s.commit()
        _record(flow, "flow_step_held", "system", {"step_id": step_id, "key": st.key, "classes": info["classes"],
                                                  "modes": info["modes"], "approvers": info["approvers"]})
    hooks.emit("flow_step_held", step_id=step_id)
    hub.publish({"type": "flow_step_updated", "flow_id": flow.id, "step_id": step_id}, flow.extensyv_id)
    return "held"
def _finish(step_id: str, status: str, *, output: dict | None = None, error: str | None = None, retry: bool = False,
            attempts: int = 1, now: datetime, wake: dict | None = None, due_at: datetime | None = None,
            hold: dict | None = None, title: str | None = None) -> str:
    with session_scope() as s:
        st = s.get(FlowStep, step_id)
        flow = s.get(Flow, st.flow_id)
        if status == "failed" and retry and attempts < MAX_ATTEMPTS:
            st.status = "ready"
            st.run_after = now + timedelta(seconds=BACKOFF_SECONDS[min(attempts, len(BACKOFF_SECONDS)) - 1])
            st.last_error = error
            st.updated_at = utcnow()
            s.add(st)
            s.commit()
            return "ready"
        st.status, st.last_error, st.updated_at = status, error, utcnow()
        if title:
            st.title = title
        if output is not None:
            st.output = output
        if wake is not None:
            st.wake = wake
        if hold:
            st.hold = hold
        if due_at is not None:
            st.due_at = due_at
        if status in ("done", "failed"):
            st.finished_at = utcnow()
        s.add(st)
        s.commit()
        extra = {"step_id": step_id, "key": st.key, "kind": st.kind}
        if status == "done":
            _record(flow, "flow_step_done", "system", extra)
        elif status == "failed":
            _record(flow, "flow_step_failed", "system", {**extra, "retryable": False})
        elif status == "awaiting_human":
            _record(flow, "flow_step_assigned", "system", {**extra, "owner_id": st.owner_id,
                                                           "classes": (hold or {}).get("classes", [])})
        uid = st.owner_id
    hub.publish({"type": "flow_step_updated", "flow_id": flow.id, "step_id": step_id}, flow.extensyv_id)
    if status == "awaiting_human":
        hooks.emit("flow_step_awaiting", step_id=step_id, user_id=uid)
    return status
# ----------------------------------------------------------------------------------------------- people answer steps
def _step_flow(s: Session, step_id: str) -> tuple[FlowStep, Flow]:
    st = s.get(FlowStep, step_id)
    if st is None:
        raise NotFound("Step not found")
    return st, s.get(Flow, st.flow_id)
def _may_act(s: Session, flow: Flow, st: FlowStep, user_id: str) -> bool:
    """Who may answer or release a step: the people the hold names; for an approval with a role, role holders;
    otherwise the step's owner or the Extensyv owner."""
    m = s.get(Extensyv, flow.extensyv_id)
    hold = st.hold or {}
    role = (st.params or {}).get("role")
    if st.kind == "approval" and role:  # a role's approval is the role's, not the Extensyv owner's
        return user_id == st.owner_id or user_id in _role_holders(s, flow.org_id, role)
    if hold.get("approvers"):
        return user_id in hold["approvers"]
    return user_id in {st.owner_id, m.owner_id}
def _sealed(user_id: str, note: str | None) -> Any:
    return crypto.seal(user_id, note.strip()) if note and note.strip() else None
def _complete(step_id: str, actor_id: str, status: str, output: dict, event: str, extra: dict | None = None) -> FlowStep:
    with session_scope() as s:
        st, flow = _step_flow(s, step_id)
        st.status, st.output, st.finished_at, st.updated_at = status, {**st.output, **output}, utcnow(), utcnow()
        if status == "failed":
            st.last_error = output.get("reason", "rejected")
        s.add(st)
        s.commit()
        s.refresh(st)
        _record(flow, event, actor_id, {"step_id": step_id, "key": st.key, "kind": st.kind,
                                        "classes": (st.hold or {}).get("classes", []), **(extra or {})})
    hub.publish({"type": "flow_step_updated", "flow_id": flow.id, "step_id": step_id}, flow.extensyv_id)
    return st
def complete_waiting(step_id: str, actor_id: str, status: str, output: dict, event: str, extra: dict | None = None) -> bool:
    """`_complete` for a step that waits on people, safe when two workers (or a hook and the scheduler) try at once: the
    conditional update lets one of them through and the other gets False and records nothing."""
    with session_scope() as s:
        st, flow = _step_flow(s, step_id)
        claimed = s.execute(update(FlowStep).where(FlowStep.id == step_id, FlowStep.status.in_(list(HUMAN_WAIT)))
                            .values(status=status, output={**st.output, **output}, finished_at=utcnow(),
                                    updated_at=utcnow(),
                                    last_error=output.get("reason", "rejected") if status == "failed" else st.last_error)).rowcount
        s.commit()
        if not claimed:
            return False
        _record(flow, event, actor_id, {"step_id": step_id, "key": st.key, "kind": st.kind,
                                        "classes": (st.hold or {}).get("classes", []), **(extra or {})})
    hub.publish({"type": "flow_step_updated", "flow_id": flow.id, "step_id": step_id}, flow.extensyv_id)
    return True
def answer_step(step_id: str, actor_id: str, answer: str, note: str | None = None) -> FlowStep:
    """A person finishes a task (`done`), an approval (`approve` | `reject`) or a check (`yes` | `no`)."""
    with session_scope() as s:
        st, flow = _step_flow(s, step_id)
        with tenancy.as_tenant(flow.org_id):
            if st.status not in HUMAN_WAIT:
                raise Conflict(f"This step is {st.status}")
            if not _may_act(s, flow, st, actor_id):
                raise AuthorityError(actor_id, "answer_step", "this step is not yours to answer")
            kind, item_id, held = st.kind, (st.output or {}).get("action_item_id"), st.status == "held"
            on_no = (st.params or {}).get("on_no", "continue")
    sealed = _sealed(actor_id, note)
    if held:
        raise Invalid("This step is held: use release")
    if kind in ("action_item", "tracker_ticket") or item_id:  # a calendar step that fell back to a task has one too
        if answer != "done":
            raise Invalid("answer must be done")
        if item_id:
            with session_scope() as s:
                actions.update(s, item_id, actor_id, status="done")  # the hook below finishes the step
        step = _complete_if_open(step_id, actor_id, "done", {"done_by": actor_id, "note": sealed}, "flow_step_done")
    elif kind == "approval":
        if answer not in ("approve", "reject"):
            raise Invalid("answer must be approve or reject")
        if answer == "approve":
            step = _complete(step_id, actor_id, "done", {"answer": "approve", "by": actor_id, "note": sealed},
                             "flow_step_done")
        else:
            step = _complete(step_id, actor_id, "failed", {"answer": "reject", "by": actor_id, "note": sealed,
                                                           "reason": "rejected by a person"}, "flow_step_failed",
                             {"retryable": False})
    elif kind == "check":
        if answer not in ("yes", "no"):
            raise Invalid("answer must be yes or no")
        if answer == "no" and on_no == "block":
            step = _complete(step_id, actor_id, "failed", {"answer": "no", "by": actor_id, "note": sealed,
                                                           "reason": "the check came back no"}, "flow_step_failed",
                             {"retryable": False})
        else:
            step = _complete(step_id, actor_id, "done", {"answer": answer, "by": actor_id, "note": sealed},
                             "flow_step_done")
    else:
        raise Invalid("This step is not answered by a person")
    return step
def _complete_if_open(step_id: str, actor_id: str, status: str, output: dict, event: str) -> FlowStep:
    with session_scope() as s:
        st = s.get(FlowStep, step_id)
        if st.status in HUMAN_WAIT:
            pass
        else:
            return st
    return _complete(step_id, actor_id, status, output, event)
def release(step_id: str, actor_id: str, action: str, note: str | None = None) -> FlowStep:
    """Settle a held step. `approve` lets the system perform the exact step (only where the class allows it),
    `did_it` says the person did it themselves, `reject` cancels the step."""
    with session_scope() as s:
        st, flow = _step_flow(s, step_id)
        with tenancy.as_tenant(flow.org_id):
            if st.status != "held":
                raise Conflict(f"This step is {st.status}")
            if actor_id not in (st.hold or {}).get("approvers", []):
                raise AuthorityError(actor_id, "release_step", "this step is held for someone else")
            hold = dict(st.hold)
            modes = hold.get("modes", [])
    sealed = _sealed(actor_id, note)
    if action == "approve":
        if registry.HUMAN_AUTHORIZES not in modes:
            raise Invalid("A person has to do this one: it cannot be approved for software")
        hold["approval"] = {"by": actor_id, "at": iso(utcnow()), "params_hash": hold["params_hash"]}
        with session_scope() as s:
            st, flow = _step_flow(s, step_id)
            st.hold, st.status, st.run_after, st.updated_at = hold, "ready", utcnow(), utcnow()
            s.add(st)
            s.commit()
            s.refresh(st)
            _record(flow, "flow_step_released", actor_id, {"step_id": step_id, "key": st.key, "action": "approve",
                                                           "classes": hold["classes"],
                                                           "params_hash": hold["params_hash"],
                                                           "note": sealed})
        hub.publish({"type": "flow_step_updated", "flow_id": flow.id, "step_id": step_id}, flow.extensyv_id)
        return st
    if action == "did_it":
        if registry.HUMAN_DOES not in modes:
            raise Invalid("This step cannot be done by hand")
        return _complete(step_id, actor_id, "done", {"done_by": actor_id, "by_hand": True, "note": sealed},
                         "flow_step_released", {"action": "did_it", "note": sealed})
    if action == "reject":
        return _complete(step_id, actor_id, "cancelled", {"rejected_by": actor_id, "note": sealed},
                         "flow_step_released", {"action": "reject", "note": sealed})
    raise Invalid("action must be approve, did_it or reject")
def retry_step(step_id: str, actor_id: str) -> FlowStep:
    with session_scope() as s:
        st, flow = _step_flow(s, step_id)
        _require_steer(s, flow, actor_id, "retry_step")
        if st.status not in ("failed", "cancelled"):
            raise Conflict(f"This step is {st.status}")
        st.status, st.attempts, st.last_error, st.run_after, st.updated_at = "ready", 0, None, utcnow(), utcnow()
        st.hold = {k: v for k, v in (st.hold or {}).items() if k != "approval"}
        s.add(st)
        if flow.status == "blocked":
            flow.status, flow.updated_at = "active", utcnow()
            s.add(flow)
        s.commit()
        s.refresh(st)
        _record(flow, "flow_step_retried", actor_id, {"step_id": step_id, "key": st.key})
    _publish(flow)
    return st
def skip_step(step_id: str, actor_id: str) -> FlowStep:
    """The owner decides that this step will not happen. Dependents then proceed. It is ledgered."""
    with session_scope() as s:
        st, flow = _step_flow(s, step_id)
        _require_steer(s, flow, actor_id, "skip_step")
        if st.status in ("done", "skipped", "running"):
            raise Conflict(f"This step is {st.status}")
        st.status, st.finished_at, st.updated_at = "skipped", utcnow(), utcnow()
        s.add(st)
        if flow.status == "blocked":
            flow.status, flow.updated_at = "active", utcnow()
            s.add(flow)
        s.commit()
        s.refresh(st)
        _record(flow, "flow_step_skipped", actor_id, {"step_id": step_id, "key": st.key,
                                                      "classes": (st.hold or {}).get("classes", [])})
    _publish(flow)
    return st
def on_action_item_changed(item_id: str, change: str = "updated", **_: Any) -> None:
    """A task finished in the tracker or the My work screen finishes the flow step it belongs to."""
    with session_scope() as s:
        item = s.get(ActionItem, item_id)
        step_id = (item.meta or {}).get("flow_step_id") if item else None
        if not step_id or item.status not in ("done", "cancelled"):
            return
        st = s.get(FlowStep, step_id)
        if st is None or st.status not in HUMAN_WAIT:
            return
        status = item.status
        flow_org = st.org_id
    actor = item.owner_id or "system"
    with tenancy.as_tenant(flow_org):
        if status == "done":
            _complete(step_id, actor, "done", {"done_by": actor, "via": "task"}, "flow_step_done")
        else:
            _complete(step_id, actor, "cancelled", {"via": "task"}, "flow_step_failed", {"retryable": False})
# ----------------------------------------------------------------------------------------------- settling flows
def _settle() -> int:
    n = 0
    with session_scope() as s:
        for flow in s.exec(select(Flow).where(Flow.status.in_(["active", "blocked"]))).all():
            steps = s.exec(select(FlowStep).where(FlowStep.flow_id == flow.id)).all()
            by_key = {x.key: x for x in steps}
            stuck = any(x.status in ("failed", "cancelled") for x in steps)
            done = all(x.status in SATISFIED for x in steps)
            new = "done" if done else "blocked" if stuck else "active"
            if new == flow.status:
                continue
            flow.status, flow.updated_at = new, utcnow()
            if new == "done":
                flow.completed_at = utcnow()
            s.add(flow)
            s.commit()
            n += 1
            with tenancy.as_tenant(flow.org_id):
                _record(flow, {"done": "flow_completed", "blocked": "flow_blocked", "active": "flow_resumed"}[new],
                        "system", {"steps": len(by_key)})
            _publish(flow)
            if new == "blocked":
                hooks.emit("flow_blocked", flow_id=flow.id)
            if new == "done":
                hooks.emit("flow_completed", flow_id=flow.id)
    return n
def _overdue(now: datetime) -> int:
    n = 0
    with session_scope() as s:
        for st in s.exec(select(FlowStep).where(FlowStep.status.in_(["awaiting_human", "held"]),
                                                FlowStep.due_at.is_not(None))).all():
            if to_utc(st.due_at) < now and not (st.wake or {}).get("overdue"):
                st.wake = {**(st.wake or {}), "overdue": iso(now)}
                s.add(st)
                s.commit()
                n += 1
                hooks.emit("flow_step_overdue", step_id=st.id)
    return n
async def tick(rt: "Runtime", now: datetime | None = None) -> dict[str, int]:
    """One pass of the scheduler duty: build proposals, then advance every active flow as far as it can go."""
    now = to_utc(now or utcnow())
    stats = {"proposed": 0, "ran": 0, "woke": 0, "settled": 0}
    with session_scope() as s:
        proposing = list(s.exec(select(Flow.id).where(Flow.status == "proposing").limit(20)).all())
    for fid in proposing:
        try:
            if await build_proposal(rt, fid):
                stats["proposed"] += 1
        except Exception:  # noqa: BLE001 - one flow's trouble does not stop the others
            log.exception("could not build flow %s", fid)
    _release_stale(now)
    for _ in range(25):
        promoted = _promote(now)
        woke = _wake(now)
        with session_scope() as s:
            ready = list(s.exec(select(FlowStep.id).where(FlowStep.status == "ready", FlowStep.run_after <= now)
                                .order_by(FlowStep.created_at, FlowStep.id).limit(25)).all())
        ran = 0
        for sid in ready:
            if _claim(sid, now):
                await execute_step(rt, sid, now)
                ran += 1
        stats["ran"] += ran
        stats["woke"] += woke
        stats["settled_followups"] = stats.get("settled_followups", 0) + builtin.sweep(now)
        stats["settled"] += _settle()
        if not (promoted or woke or ran):
            break
    _overdue(now)
    return stats
# ----------------------------------------------------------------------------------------------- reading
def step_out(st: FlowStep, names: dict[str, str], viewer_id: str | None = None, flow: Flow | None = None,
             s: Session | None = None) -> dict[str, Any]:
    hold = st.hold or {}
    can_act = False
    if viewer_id and st.status in HUMAN_WAIT and s is not None and flow is not None:
        can_act = _may_act(s, flow, st, viewer_id)
    output = {k: v for k, v in (st.output or {}).items() if not crypto.is_sealed(v)}
    ref = None
    if s is not None and st.kind in kinds.BUILTIN_KINDS:
        ref = builtin.ref_out(s, st)
        if viewer_id and st.status in HUMAN_WAIT:
            can_act = bool(ref and viewer_id in ref["pending_ids"])  # the people the follow-up still waits for
        if ref:
            ref = {k: v for k, v in ref.items() if k != "pending_ids"}
    return {"ref": ref, "id": st.id, "flow_id": st.flow_id, "key": st.key, "kind": st.kind, "title": st.title,
            "owner_id": st.owner_id, "owner_name": names.get(st.owner_id or ""), "depends_on": st.depends_on,
            "status": st.status, "locked": st.locked, "due_at": iso(st.due_at), "attempts": st.attempts,
            "last_error": st.last_error, "output": output,
            "params": {k: v for k, v in (st.params or {}).items() if k not in ("payload", "questions")},  # a quiz key is never shown
            "hold": {"classes": hold.get("classes", []), "modes": hold.get("modes", []),
                     "approvers": hold.get("approvers", []), "approved": bool(hold.get("approval")),
                     "human": hold.get("human", False)} if hold else None,
            "overdue": bool((st.wake or {}).get("overdue")), "can_act": can_act,
            "started_at": iso(st.started_at), "finished_at": iso(st.finished_at)}
def flow_out(s: Session, flow: Flow, viewer_id: str | None = None) -> dict[str, Any]:
    steps = s.exec(select(FlowStep).where(FlowStep.flow_id == flow.id)
                   .order_by(FlowStep.created_at, FlowStep.id)).all()
    m = s.get(Extensyv, flow.extensyv_id)
    names = _names(s, [x.owner_id for x in steps] + [flow.accepted_by, m.owner_id])
    return {"id": flow.id, "extensyv_id": flow.extensyv_id, "extensyv_title": m.title, "decision_id": flow.decision_id,
            "template": flow.template_key, "title": flow.title, "status": flow.status,
            "anchor": {"event": flow.anchor_event_type, "hash": flow.anchor_event_hash},
            "proposer": (flow.meta or {}).get("proposer"), "accepted_by": flow.accepted_by,
            "accepted_by_name": names.get(flow.accepted_by or ""), "created_at": iso(flow.created_at),
            "completed_at": iso(flow.completed_at),
            "can_steer": bool(viewer_id and _can_steer(s, flow, viewer_id)),
            "steps": [step_out(x, names, viewer_id, flow, s) for x in steps]}
def for_extensyv(s: Session, extensyv_id: str, viewer_id: str | None) -> list[dict[str, Any]]:
    flows = s.exec(select(Flow).where(Flow.extensyv_id == extensyv_id, Flow.status != "proposing")
                   .order_by(Flow.created_at, Flow.id)).all()
    return [flow_out(s, f, viewer_id) for f in flows]
def waiting(s: Session, org_id: str, user_id: str) -> dict[str, list[dict[str, Any]]]:
    """Steps waiting on this person, and steps in their Extensyvs waiting on someone else."""
    rows = s.exec(select(FlowStep, Flow).where(FlowStep.flow_id == Flow.id, Flow.org_id == org_id,
                                               Flow.status.in_(["active", "blocked"]),
                                               FlowStep.status.in_(list(HUMAN_WAIT)))).all()
    mine, theirs = [], []
    names = _names(s, [st.owner_id for st, _ in rows])
    for st, flow in rows:
        item = {**step_out(st, names, user_id, flow, s), "flow_title": flow.title, "extensyv_id": flow.extensyv_id,
                "extensyv_title": s.get(Extensyv, flow.extensyv_id).title}
        if item["can_act"]:
            mine.append(item)
        elif s.get(Extensyv, flow.extensyv_id).owner_id == user_id:
            theirs.append(item)
    return {"waiting_on_me": mine, "i_am_waiting_on": theirs}
