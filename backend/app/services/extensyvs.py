"""Extensyv lifecycle: create -> invitees set mandates -> lock -> start -> (deliberate) -> closed."""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from sqlalchemy import func
from sqlmodel import Session, select

from ..db import session_scope
from ..events import hub
from ..models import Decision, Mandate, Extensyv, User
from ..orchestrator import constraints
from ..orchestrator.authority import AuthorityError
from ..util import iso, to_utc, utcnow
from . import audit, decisions, governance, guests, ledger, mandate_basis, notify
from .errors import Conflict, Invalid, NotFound

if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime

AUTHORITY_LEVELS = {"decider", "consulted", "informed"}


def get_mandate(s: Session, extensyv_id: str, user_id: str) -> Mandate:
    m = s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id, Mandate.user_id == user_id)).first()
    if not m:
        raise NotFound("You are not a participant of this space")
    return m


def get_mandate_or_none(s: Session, extensyv_id: str, user_id: str) -> Mandate | None:
    return s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id, Mandate.user_id == user_id)).first()


def _require_user(s: Session, user_id: str, org_id: str) -> User:
    """Participants must be active members of the Extensyv's organization (tenant boundary)."""
    from .orgs import get_membership
    u = s.get(User, user_id)
    m = get_membership(s, org_id, user_id) if u else None
    if not u or u.status != "active" or not m or m.status != "active":
        raise Invalid(f"Unknown user {user_id}")
    return u


def create_extensyv(s: Session, org_id: str, owner_id: str, *, title: str, objective: str = "", agenda: list[str] | None = None,
                  constraint_list: list[dict] | None = None, start_time: datetime, duration_minutes: int = 30,
                  invitees: list[dict] | None = None, decision_specs: list[dict] | None = None,
                  fmt: str = "decision", effort: str | None = None, format_config: dict | None = None,
                  shadow: bool = False, agent_model_id: str | None = None) -> Extensyv:
    from . import formats
    owner = _require_user(s, owner_id, org_id)
    try:
        cons = [c.model_dump() for c in constraints.parse(constraint_list or [])]
    except ValueError as e:
        raise Invalid(f"Invalid constraint: {e}") from e
    decision_specs = [dict(d) for d in decision_specs or []]
    config = formats.validate_config(fmt, format_config, objective=objective, has_decisions=bool(decision_specs))
    if effort is not None and effort not in formats.EFFORTS:
        raise Invalid(f"effort must be one of {list(formats.EFFORTS)}")
    if fmt == "incident":  # short timeouts: the decision is due within the Extensyv's slot (at least an hour)
        for spec in decision_specs:
            if not spec.get("deadline"):
                spec["deadline"] = to_utc(start_time) + timedelta(minutes=max(duration_minutes, 60))
    extensyv = Extensyv(title=title.strip(), objective=objective.strip(), agenda=[a for a in (agenda or []) if a.strip()],
                    constraints=cons, org_id=org_id, owner_id=owner_id, start_time=to_utc(start_time),
                    duration_minutes=duration_minutes, format=fmt, format_config=config,
                    effort=effort or formats.derive_effort(fmt, decision_specs, config), effort_auto=effort is None,
                    shadow=shadow)
    s.add(extensyv)
    s.flush()  # the Extensyv row first: row-level security checks mandates against it
    from . import ai_catalog
    own_model = ai_catalog.check_selectable(s, org_id, agent_model_id)  # the owner's agent runs on the model they picked, if any
    s.add(Mandate(extensyv_id=extensyv.id, user_id=owner_id, authority_level="decider", agent_model_id=own_model))
    seen = {owner_id}
    for inv in invitees or []:
        uid, level = inv["user_id"], inv.get("authority_level", "consulted")
        if uid in seen:
            continue
        _require_user(s, uid, org_id)
        guests.check_invitable(s, org_id, None, uid, level)
        if level not in AUTHORITY_LEVELS:
            raise Invalid(f"authority_level must be one of {sorted(AUTHORITY_LEVELS)}")
        s.add(Mandate(extensyv_id=extensyv.id, user_id=uid, authority_level=level))
        seen.add(uid)
    if config.get("decider_id") is not None and config["decider_id"] not in seen:
        raise Invalid("format_config.decider_id must be a participant of this space")
    s.commit()
    ledger.record(extensyv.id, "extensyv_created", owner_id,
                  {"title": extensyv.title, "objective": extensyv.objective, "constraints": cons,
                   "start_time": iso(extensyv.start_time), "participants": sorted(seen),
                   "format": extensyv.format, "effort": extensyv.effort, **({"shadow": True} if shadow else {})})
    # the organization's audit chain registers every Extensyv, so a ledger chain cannot vanish without a trace
    audit.record(org_id, "extensyv_created", owner_id, target_id=extensyv.id, payload={"title": extensyv.title})
    for spec in decision_specs:
        decisions.create_decision(s, extensyv, owner_id, **spec)
    for uid in seen - {owner_id}:
        notify.extensyv_invitation(org_id, uid, extensyv.title, extensyv.id, owner.name)
    from . import hooks
    hooks.emit("extensyv_created", extensyv_id=extensyv.id)
    return extensyv


def invite(s: Session, extensyv: Extensyv, actor_id: str, user_id: str, level: str = "consulted") -> Mandate:
    if actor_id != extensyv.owner_id:
        raise AuthorityError(actor_id, "invite", "only the owner can invite")
    if extensyv.status != "setup":
        raise Conflict("Invitations are closed once mandates are locked")
    if level not in AUTHORITY_LEVELS:
        raise Invalid(f"authority_level must be one of {sorted(AUTHORITY_LEVELS)}")
    _require_user(s, user_id, extensyv.org_id)
    guests.check_invitable(s, extensyv.org_id, extensyv.id, user_id, level)
    existing = s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv.id, Mandate.user_id == user_id)).first()
    if existing:
        existing.authority_level = level
        s.add(existing)
        s.commit()
        return existing
    m = Mandate(extensyv_id=extensyv.id, user_id=user_id, authority_level=level)
    s.add(m)
    s.commit()
    ledger.record(extensyv.id, "participant_invited", actor_id, {"user_id": user_id, "authority_level": level})
    inviter = s.get(User, actor_id)
    notify.extensyv_invitation(extensyv.org_id, user_id, extensyv.title, extensyv.id, inviter.name if inviter else "The owner")
    hub.publish({"type": "extensyv_updated"}, extensyv.id)
    return m


KEEP = object()  # "not given": the model choice is left as it is


def _mandate_has_content(m: Mandate) -> bool:
    """Whether a mandate says anything a person would want carried forward. One definition, shared with the card's basis."""
    return mandate_basis.has_content(m)


def _previous_mandate_row(s: Session, extensyv_id: str, user_id: str) -> tuple[Mandate, Extensyv, str] | None:
    """The row the offer is built from, plus this Extensyv's authority level: same organization, same person,
    another Extensyv, and something in it.

    The same authority level first: what a decider wrote for a decision is not what they wrote as a consultant.
    """
    extensyv = s.get(Extensyv, extensyv_id)
    mine = s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id, Mandate.user_id == user_id)).first()
    if extensyv is None or mine is None or mine.configured:
        return None  # already written for this one: the offer would only invite overwriting it
    rows = s.exec(
        select(Mandate, Extensyv)
        .join(Extensyv, Extensyv.id == Mandate.extensyv_id)  # type: ignore[arg-type]
        .where(Mandate.user_id == user_id, Mandate.extensyv_id != extensyv_id, Extensyv.org_id == extensyv.org_id,
               Mandate.configured == True)  # noqa: E712
        .order_by(func.coalesce(Mandate.locked_at, Mandate.created_at).desc())
    ).all()
    ordered = [r for r in rows if r[0].authority_level == mine.authority_level] + \
              [r for r in rows if r[0].authority_level != mine.authority_level]
    picked = next(((m, prev) for m, prev in ordered if _mandate_has_content(m)), None)
    return None if picked is None else (picked[0], picked[1], mine.authority_level)


def has_previous_mandate(s: Session, extensyv_id: str, user_id: str) -> bool:
    """Whether this person would be offered one. Used to word the "set your mandate" ping honestly."""
    return _previous_mandate_row(s, extensyv_id, user_id) is not None


def previous_mandate(s: Session, extensyv_id: str, user_id: str) -> dict[str, Any] | None:
    """The person's last configured mandate, offered as a starting point on this Extensyv.

    A mandate belongs to one Extensyv, so without this every meeting asks the same person the same question again:
    that repetition, not the meeting, is the administrative load the product claims to remove. The offer is
    read-only — it fills a form the person still has to read, edit, save and lock — and it is never applied on its
    own. Same organization only, and only the person's own mandate: nobody's positions travel to anyone else.
    """
    picked = _previous_mandate_row(s, extensyv_id, user_id)
    if picked is None:
        return None
    m, prev, my_level = picked
    extensyv = s.get(Extensyv, extensyv_id)
    prefs = m.preferences or {}
    from . import ai_catalog
    model = m.agent_model_id
    if model and model not in {x["id"] for x in ai_catalog.selectable(s, extensyv.org_id)}:
        model = None  # the model they chose is no longer offered: leave the organization's default
    return {
        "available": True,
        "extensyv_id": prev.id, "extensyv_title": prev.title,
        "authority_level": m.authority_level, "same_authority_level": m.authority_level == my_level,
        "locked_at": iso(m.locked_at or m.created_at),
        "preferences": {"priorities": list(prefs.get("priorities") or []),
                        "red_lines": list(prefs.get("red_lines") or []),
                        "notes": str(prefs.get("notes") or "")},
        "rules": list(m.rules or []),
        "escalation_thresholds": dict(m.escalation_thresholds or {}),
        "agent_model_id": model,
    }


def agent_model_record(s: Session, org_id: str, model_row_id: str | None) -> dict[str, str] | None:
    """What the record says about the model behind an agent: its name and its provider's, never a key."""
    from ..models import AiModel
    m = s.get(AiModel, model_row_id) if model_row_id else None
    if m is None:
        return None
    from . import ai_catalog
    names = {x["id"]: x["name"] for x in ai_catalog.providers_out(s, org_id)}
    return {"model": m.model_id, "provider": names.get(m.provider_id, "")}
def set_mandate(s: Session, extensyv_id: str, user_id: str, *, preferences: dict, rules: list[str],
                escalation_thresholds: dict, agent_model_id: object = KEEP) -> Mandate:
    m = get_mandate(s, extensyv_id, user_id)
    extensyv = decisions.get_extensyv(s, extensyv_id)
    if m.locked or extensyv.status != "setup":
        raise Conflict("The mandate is locked")
    if agent_model_id is not KEEP:  # the person's choice, from what the organization offers
        from . import ai_catalog
        m.agent_model_id = ai_catalog.check_selectable(s, extensyv.org_id, agent_model_id)  # type: ignore[arg-type]
    m.preferences, m.rules, m.escalation_thresholds = preferences, [r for r in rules if r.strip()], escalation_thresholds
    m.configured = True
    s.add(m)
    s.commit()
    hub.publish({"type": "extensyv_updated"}, extensyv_id)
    return m


def amend_mandate(s: Session, extensyv: Extensyv, mandate: Mandate, actor_id: str, *, notes_append: str | None = None,
                  red_lines_add: list[str] | None = None, priorities: list[str] | None = None) -> Mandate:
    """Amend a mandate, also while the Extensyv runs (locking only freezes the setup-time configuration). Every
    round reloads mandates (orchestrator/context.load_context), so classic stations see the change on their next
    turn; harness agents re-read it with get_my_mandate. The ledger records that it changed, not how."""
    if extensyv.status == "closed":
        raise Conflict("The space is closed")
    if mandate is None or mandate.user_id != actor_id:  # only the principal amends their own mandate
        raise NotFound("You are not a participant of this space")
    notes = (notes_append or "").strip()
    red_lines = [r.strip()[:300] for r in red_lines_add or [] if r.strip()]
    prios = [p.strip()[:100] for p in priorities or [] if p.strip()] if priorities is not None else None
    if not notes and not red_lines and prios is None:
        raise Invalid("Nothing to amend: give notes_append, red_lines_add or priorities")
    prefs = dict(mandate.preferences or {})
    if notes:
        prefs["notes"] = f"{prefs.get('notes', '')}\n[Amended {iso(utcnow())}] {notes}".strip()
    if red_lines:
        current = list(prefs.get("red_lines") or [])
        prefs["red_lines"] = current + [r for r in red_lines if r not in current]
    if prios is not None:
        prefs["priorities"] = prios
    mandate.preferences = prefs  # a new dict, so the JSON column is written
    mandate.configured = True
    s.add(mandate)
    s.commit()
    s.refresh(mandate)
    ledger.record(extensyv.id, "mandate_amended", actor_id, {"amended": True})  # content stays private
    hub.publish({"type": "extensyv_updated"}, extensyv.id)
    return mandate


async def lock_mandate(rt: "Runtime", extensyv_id: str, user_id: str) -> Mandate:
    with session_scope() as s:
        m = get_mandate(s, extensyv_id, user_id)
        extensyv = decisions.get_extensyv(s, extensyv_id)
        if extensyv.status != "setup":
            raise Conflict("Mandates are already locked")
        if not m.locked:
            if m.agent_model_id:  # the choice must still stand when it is locked: the lock is what the agent will run with
                from . import ai_catalog
                if m.agent_model_id not in {x["id"] for x in ai_catalog.selectable(s, extensyv.org_id)}:
                    raise Conflict("The model you chose for your agent is no longer offered. Pick another, or the organization's default.")
            m.locked, m.locked_at = True, utcnow()
            s.add(m)
            s.commit()
            newly = True
        else:
            newly = False
        model = agent_model_record(s, extensyv.org_id, m.agent_model_id)
        all_locked = all(x.locked for x in s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id)).all())
        # Everyone having locked does not lock the Extensyv while its agenda is empty: the last person to lock is
        # usually not the owner, and telling them to add a decision would be asking them for something they cannot
        # do. The Extensyv stays in setup, and the owner's next "lock all" (or start) completes it.
        agenda_ready = has_agenda(s, extensyv)
    if newly:
        # the same shape as a lock pressed by the owner: whose mandate, whether someone else locked it, what it was
        ledger.record(extensyv_id, "mandate_locked", user_id, {"user_id": user_id, "forced": False, **mandate_basis.lock_fields(m),
                                                             **({"agent_model": model} if model else {})})
        hub.publish({"type": "extensyv_updated"}, extensyv_id)
    if all_locked and agenda_ready:
        await _lock_extensyv(rt, extensyv_id, "system")
    return m


async def lock_all(rt: "Runtime", extensyv_id: str, actor_id: str) -> Extensyv:
    """Owner locks everyone's mandate (unconfigured agents run on defaults) and the Extensyv with it."""
    with session_scope() as s:
        extensyv = decisions.get_extensyv(s, extensyv_id)
        if actor_id != extensyv.owner_id:
            raise AuthorityError(actor_id, "lock", "only the owner can lock all mandates")
        if extensyv.status != "setup":
            raise Conflict("Mandates are already locked")
        require_agenda(s, extensyv)  # before anything is frozen, so the owner can still fix it
    await _lock_extensyv(rt, extensyv_id, actor_id)
    with session_scope() as s:
        return decisions.get_extensyv(s, extensyv_id)


def has_agenda(s: Session, extensyv: Extensyv) -> bool:
    """False for a decision Extensyv with no decisions, which has nothing to deliberate. Every other format is fine."""
    from ..services import formats
    if not formats.uses_protocol(extensyv.format):
        return True
    return s.exec(select(Decision.id).where(Decision.extensyv_id == extensyv.id)).first() is not None


def require_agenda(s: Session, extensyv: Extensyv) -> None:
    """Locking or starting a decision Extensyv with no decisions is silent damage.

    Locking one freezes an empty agenda and disables Start (which needs a decision to run), so the Extensyv can never
    be started and never be edited again: it is stuck in `locked` for good. Starting one is worse, it closes itself
    immediately with an empty outcome. So the check happens at lock time, while the owner can still add a decision.
    """
    if not has_agenda(s, extensyv):
        raise Conflict("Add at least one decision first. Locking now would freeze an empty agenda, and the space "
                       "could not be started or edited afterwards.")


def require_satisfiable_constraints(s: Session, extensyv: Extensyv) -> None:
    """Refuse constraints that no participant could ever satisfy.

    Two kinds block a decision permanently: `required_signoff` naming a functional role nobody in the space holds
    (`authority.check_signoff` only lets the holder sign), and `approval_above` naming an approver who is not a
    participant (only that person may commit). `decisions.commit_blockers` then fails every attempt, there is no
    override — not even taking over the deliberation — and constraints cannot be edited after creation. So the space
    becomes undecidable with no way back.

    Checked at lock time, not at creation, for the same reason as `require_agenda`: participants can still be invited
    while the space is in `setup`, and only locking freezes the participant list.
    """
    cons = constraints.parse(extensyv.constraints)
    if not cons:
        return
    from .orgs import functional_roles

    participants = {m.user_id for m in s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv.id)).all()}
    held: set[str] = set()
    for uid in participants:
        held |= set(functional_roles(s, extensyv.org_id, uid))
    problems: list[str] = []
    for c in cons:
        if c.kind == "required_signoff" and c.params["role"] not in held:
            problems.append(f"“{c.label or 'a sign-off'}” needs someone with the “{c.params['role']}” role and no "
                            f"participant has it (roles held: {', '.join(sorted(held)) or 'none'})")
        elif c.kind == "approval_above":
            approver = constraints.approver_for(c, extensyv.owner_id)
            if approver not in participants:
                problems.append(f"“{c.label or 'an approval threshold'}” names “{approver}” as approver, who is not "
                                "a participant of this space")
    if problems:
        raise Conflict("These constraints could never be satisfied, so the decision could never be approved: "
                       + "; ".join(problems) + ". Invite someone who holds the role, or remove the constraint.")


async def _lock_extensyv(rt: "Runtime", extensyv_id: str, actor_id: str, autostart: bool = True) -> None:
    newly: list[str] = []
    basis: dict[str, dict[str, bool]] = {}  # what each newly locked mandate was, recorded with its lock
    with session_scope() as s:
        extensyv = decisions.get_extensyv(s, extensyv_id)
        if extensyv.status != "setup":
            return
        require_agenda(s, extensyv)
        if actor_id != "system":  # the scheduler cannot fix a bad constraint, and raising would strand the space
            require_satisfiable_constraints(s, extensyv)
        for m in s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id)).all():
            if not m.locked:
                m.locked, m.locked_at = True, utcnow()
                s.add(m)
                newly.append(m.user_id)
                basis[m.user_id] = mandate_basis.lock_fields(m)
        models = {m.user_id: agent_model_record(s, extensyv.org_id, m.agent_model_id) for m in s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id)).all()}
        extensyv.status = "locked"
        s.add(extensyv)
        s.commit()
        start_time = extensyv.start_time
    for uid in newly:
        ledger.record(extensyv_id, "mandate_locked", actor_id, {"user_id": uid, "forced": actor_id != uid, **basis[uid], **({"agent_model": models[uid]} if models.get(uid) else {})})
    ledger.record(extensyv_id, "extensyv_locked", actor_id, {})
    hub.publish({"type": "extensyv_updated"}, extensyv_id)
    if autostart and to_utc(start_time) <= utcnow():
        await start(rt, extensyv_id, "system")


async def lock_all_at_start(rt: "Runtime", extensyv_id: str) -> None:
    """The scheduler's path: start time arrived while mandates were still open. Lock them as they are."""
    await _lock_extensyv(rt, extensyv_id, "system")


async def start(rt: "Runtime", extensyv_id: str, actor_id: str) -> Extensyv:
    """Begin deliberation. The owner can call this ('run now'); the scheduler calls it at start_time."""
    with session_scope() as s:
        extensyv = decisions.get_extensyv(s, extensyv_id)
        if actor_id not in ("system", extensyv.owner_id):
            raise AuthorityError(actor_id, "start", "only the owner can start the space")
        status = extensyv.status
        # Checked again here, not only at lock time: an Extensyv locked before this rule existed is still out there,
        # and starting it would close it on the spot with nothing decided.
        require_agenda(s, extensyv)
    if status == "setup":
        await _lock_extensyv(rt, extensyv_id, actor_id, autostart=False)
    elif status != "locked":
        raise Conflict(f"Cannot start a space that is {status}")
    await rt.orchestrator.start_extensyv(extensyv_id, actor_id)
    with session_scope() as s:
        return decisions.get_extensyv(s, extensyv_id)


# ----------------------------------------------------------------------------------------------- serialisation
def mandate_out(m: Mandate, full: bool) -> dict[str, Any]:
    base = {"id": m.id, "extensyv_id": m.extensyv_id, "user_id": m.user_id, "authority_level": m.authority_level,
            "configured": m.configured, "locked": m.locked, "locked_at": iso(m.locked_at),
            "agent_state": m.agent_state}
    if full:  # a mandate's content is private to its principal
        base.update(preferences=m.preferences, rules=m.rules, escalation_thresholds=m.escalation_thresholds, agent_model_id=m.agent_model_id)
    return base


def extensyv_out(s: Session, extensyv: Extensyv, viewer_id: str) -> dict[str, Any]:
    mandates = s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv.id).order_by(Mandate.created_at)).all()
    users = {u.id: u for u in s.exec(select(User).where(User.id.in_([m.user_id for m in mandates]))).all()}
    from ..models import Membership
    member_rows = s.exec(select(Membership).where(
        Membership.org_id == extensyv.org_id, Membership.user_id.in_([m.user_id for m in mandates]))).all()
    roles = {ms.user_id: ms.functional_roles for ms in member_rows}
    guest_ids = {ms.user_id for ms in member_rows if ms.role == "guest"}
    decs = s.exec(select(Decision).where(Decision.extensyv_id == extensyv.id).order_by(Decision.created_at)).all()
    return {
        "id": extensyv.id, "title": extensyv.title, "objective": extensyv.objective, "agenda": extensyv.agenda,
        "constraints": extensyv.constraints, "owner_id": extensyv.owner_id, "start_time": iso(extensyv.start_time),
        "duration_minutes": extensyv.duration_minutes, "status": extensyv.status, "channel_id": extensyv.channel_id,
        "created_at": iso(extensyv.created_at),
        "format": extensyv.format, "effort": extensyv.effort, "effort_auto": extensyv.effort_auto,
        "shadow": extensyv.shadow, "format_config": extensyv.format_config or {}, "outcome_status": _outcome_status(s, extensyv.id),
        "participants": [{**mandate_out(m, full=(m.user_id == viewer_id)),
                          "name": users[m.user_id].name if m.user_id in users else m.user_id,
                          "title": users[m.user_id].title if m.user_id in users else "",
                          "roles": roles.get(m.user_id, []), "is_guest": m.user_id in guest_ids} for m in mandates],
        "decision_summaries": [{"id": d.id, "title": d.title, "status": d.status, "phase": d.phase,
                                "decider_id": d.decider_id, "rule": d.rule or "single",
                                "tally": governance.tally(s, d)} for d in decs],
    }


def _outcome_status(s: Session, extensyv_id: str) -> str | None:
    from ..models import FormatOutcome
    return s.exec(select(FormatOutcome.status).where(FormatOutcome.extensyv_id == extensyv_id)).first()


def decision_out(s: Session, d: Decision) -> dict[str, Any]:
    return {
        "id": d.id, "extensyv_id": d.extensyv_id, "title": d.title, "description": d.description,
        "decision_type": d.decision_type, "options": d.options, "decider_id": d.decider_id,
        "deadline": iso(d.deadline), "status": d.status, "phase": d.phase, "iteration": d.iteration,
        "takeover_by": d.takeover_by, "chosen_option_id": d.chosen_option_id, "created_at": iso(d.created_at),
        "signoffs": sorted(decisions.signoff_roles(s, d.id)),
        **governance.decision_fields(s, d),
    }
