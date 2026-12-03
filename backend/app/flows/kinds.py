"""Step kinds: what a flow step can do. Each kind declares the action classes it touches (`reserved.capabilities`), so
the gate can hold it for a person. A kind is either
  human      a person does the work (a task, an approval, a check). The step waits for them. When it carries a
             `reserved_class` param it is the reserved action itself, done by a person: payments, signatures, filings.
  software   Extensyv does it (draft, notify, book, file, call, open an Extensyv). Reserved classes hold it for approval.
  built-in   a human kind that opens a follow-up inside Extensyv (a poll, a course with grading, a signature request) and waits
             until the people involved have finished it. The step is done by those people through their own screens.
No kind can move money, sign or decide. Those are human steps or they do not exist.
"""
from __future__ import annotations
import hashlib
import json
import logging
import re
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
import httpx
from sqlmodel import select
from ..db import session_scope
from ..models import Course, Mandate, Extensyv, Membership, Poll, SignatureRequest, User
from ..reserved import capabilities, registry
from ..services import actions, courses, knowledge, notify, polls, signatures
from ..services.errors import Conflict, Forbidden, Invalid, NotFound
from ..util import iso
from . import stations
if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime
log = logging.getLogger("extensyv.flows")
http_factory: Callable[[], httpx.AsyncClient] | None = None  # tests replace this
KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
@dataclass
class Handle:
    """What a handler gets: the step as it runs now, with its parameters already filled in."""
    rt: "Runtime"
    org_id: str
    flow_id: str
    step_id: str
    key: str
    kind: str
    title: str
    params: dict[str, Any]
    owner_id: str | None
    extensyv_id: str
    extensyv_owner_id: str
    decision_id: str | None
    scope: dict[str, Any]
    now: datetime
    hold: dict[str, Any] = field(default_factory=dict)
    @property
    def responsible(self) -> str:
        return self.owner_id or self.extensyv_owner_id
@dataclass
class Outcome:
    status: str  # done | awaiting_human | waiting | failed
    output: dict[str, Any] = field(default_factory=dict)
    wake: dict[str, Any] = field(default_factory=dict)
    error: str | None = None
    due_at: datetime | None = None
    retry: bool = False  # a failed step may be retried with backoff (transient trouble)
Handler = Callable[[Handle], Awaitable[Outcome]]
@dataclass(frozen=True)
class Kind:
    name: str
    handler: Handler
    capability: str  # "flow.step.<name>"; `reserved_capability` replaces it when the step carries a reserved class
    human: bool = False
    summary: str = ""
    builtin: bool = False  # opens a poll, course or signature request and waits for the people involved
    reserved_class: str | None = None  # a class the step always carries, whatever its params say
def due(h: Handle, default_days: float) -> datetime:
    return h.now + timedelta(days=float(h.params.get("due_days", default_days)))
# ----------------------------------------------------------------------------------------------- helpers
def _participants(extensyv_id: str) -> list[str]:
    with session_scope() as s:
        return [m.user_id for m in s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id)).all()]
def resolve_people(h_or_extensyv: tuple[str, str, str | None], refs: list[str]) -> tuple[list[str], list[str]]:
    """(user ids, outside e-mail addresses) for refs such as participants, owner, decider, a user id or an address."""
    extensyv_id, owner_id, decision_id = h_or_extensyv
    users: list[str] = []
    outside: list[str] = []
    for ref in refs:
        ref = str(ref)
        if ref == "participants":
            users += _participants(extensyv_id)
        elif ref == "owner":
            users.append(owner_id)
        elif ref == "decider":
            from ..models import Decision
            with session_scope() as s:
                d = s.get(Decision, decision_id) if decision_id else None
            users.append(d.decider_id if d else owner_id)
        elif EMAIL_RE.match(ref):
            outside.append(ref.lower())
        else:
            users.append(ref)
    return list(dict.fromkeys(users)), list(dict.fromkeys(outside))
def split_outside(org_id: str, emails: list[str]) -> tuple[list[str], list[str]]:
    """Of these addresses, which belong to active members of the organization (as user ids) and which do not."""
    inside: list[str] = []
    outside: list[str] = []
    with session_scope() as s:
        for e in emails:
            u = s.exec(select(User).where(User.email == e, User.status == "active")).first()
            m = (s.exec(select(Membership).where(Membership.org_id == org_id, Membership.user_id == u.id,
                                                 Membership.status == "active")).first() if u else None)
            if m is not None and m.role != "guest":
                inside.append(u.id)
            else:
                outside.append(e)
    return inside, outside
def external_recipients(org_id: str, extensyv_id: str, owner_id: str, decision_id: str | None,
                        params: dict[str, Any]) -> tuple[list[str], list[str]]:
    users, emails = resolve_people((extensyv_id, owner_id, decision_id), list(params.get("to") or []))
    inside, outside = split_outside(org_id, emails)
    return list(dict.fromkeys(users + inside)), outside
def params_hash(kind: str, params: dict[str, Any]) -> str:
    raw = json.dumps({"kind": kind, "params": params}, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(raw.encode()).hexdigest()
# ----------------------------------------------------------------------------------------------- human kinds
async def run_action_item(h: Handle) -> Outcome:
    """A task for a person, as an ActionItem (so reminders, tracker sync and the My work screen all apply)."""
    with session_scope() as s:
        item = actions.create(s, extensyv_id=h.extensyv_id, title=h.title, created_by="system",
                              detail=str(h.params.get("detail") or ""), owner_id=h.responsible,
                              due_date=due(h, 7), decision_id=h.decision_id, source="flow",
                              meta={"flow_id": h.flow_id, "flow_step_id": h.step_id,
                                    **({"reserved_class": h.params["reserved_class"]}
                                       if h.params.get("reserved_class") else {})})
        item_id = item.id
    return Outcome("awaiting_human", {"action_item_id": item_id}, due_at=due(h, 7))
async def run_tracker_ticket(h: Handle) -> Outcome:
    """The same task, intended for the organization's tracker: the existing sync mirrors it to Jira, Linear or Asana
    when one is connected, and a status change there completes the step."""
    out = await run_action_item(h)
    out.output["tracker"] = True
    return out
async def run_human_question(h: Handle) -> Outcome:
    """Approval and check: a person answers. The question is on the step; the answer arrives through the API."""
    return Outcome("awaiting_human", {}, due_at=due(h, 7))
# ----------------------------------------------------------------------------------------------- software kinds
async def run_draft_document(h: Handle) -> Outcome:
    brief = {"purpose": str(h.params.get("purpose") or "A short summary."), "decision": h.scope.get("decision", {}),
             "extensyv": h.scope.get("extensyv", {}), "earlier_steps": h.scope.get("steps", {})}
    from ..llm import metering
    try:
        with metering.for_org(h.org_id):
            out = await stations.draft(h.rt.llm, brief)
    except Exception as e:  # noqa: BLE001 - a draft that cannot be written is a failed step, never made-up text
        return Outcome("failed", error=f"The draft could not be written: {type(e).__name__}: {str(e)[:200]}", retry=True)
    return Outcome("done", {"title": out.title, "body": out.body})
async def run_notify(h: Handle) -> Outcome:
    users, outside = external_recipients(h.org_id, h.extensyv_id, h.extensyv_owner_id, h.decision_id, h.params)
    subject, body = str(h.params.get("subject") or h.title)[:200], str(h.params.get("body") or "")
    if not users and not outside:
        return Outcome("failed", error="There is nobody to tell")
    link = f"/extensyvs/{h.extensyv_id}"
    from ..config import get_settings
    text = f"{body}\n\n{get_settings().public_url.rstrip('/')}{link}\n"
    sent = 0
    with session_scope() as s:
        for uid in users:
            u = s.get(User, uid)
            if u and u.status == "active" and u.email:
                notify.enqueue(u.email, subject, text, h.org_id)
                sent += 1
    for email in outside:
        notify.enqueue(email, subject, text, h.org_id)
        sent += 1
    return Outcome("done", {"recipients": [f"user:{u}" for u in users], "outside": len(outside), "queued": sent})
async def run_calendar_event(h: Handle) -> Outcome:
    """Book through the existing booking job. Without a calendar the step becomes a task, so nothing is hidden."""
    from ..integrations import calendar, jobs
    from ..integrations.http import NotConnected
    with session_scope() as s:
        try:
            connected = calendar.resolve_calendar(s, h.org_id, h.extensyv_owner_id) is not None
        except NotConnected:
            connected = False
    if not connected:
        out = await run_action_item(h)
        out.output["fallback"] = "no calendar is connected: a person schedules it"
        return out
    attendees, _ = resolve_people((h.extensyv_id, h.extensyv_owner_id, h.decision_id),
                                  list(h.params.get("attendees") or ["participants"]))
    job_id = jobs.enqueue(h.org_id, "book_meeting", target_id=h.extensyv_id, payload={
        "extensyv_id": h.extensyv_id, "decision_id": h.decision_id, "reason": h.title[:500],
        "minutes": max(15, min(int(h.params.get("minutes") or 30), 180)), "attendee_ids": attendees,
        "agenda": [str(a)[:300] for a in h.params.get("agenda") or []]})
    return Outcome("waiting", {"job_id": job_id}, wake={"job_id": job_id})
async def run_publish_minutes(h: Handle) -> Outcome:
    from ..services import minutes
    visibility = h.params.get("visibility", "extensyv")
    if visibility not in ("extensyv", "org"):
        return Outcome("failed", error="Minutes can be filed for the Extensyv or the organization")
    with session_scope() as s:
        m = s.get(Extensyv, h.extensyv_id)
        body, _mime = minutes.render_minutes(s, m, "html")
        slug = re.sub(r"[^a-z0-9]+", "-", m.title.lower()).strip("-")[:40] or "extensyv"
        doc = knowledge.ingest(s, org_id=h.org_id, extensyv_id=h.extensyv_id, owner_id=m.owner_id,
                               filename=f"minutes-{slug}.html", content=body, mime="text/html", visibility=visibility)
        doc_id = doc.id
    return Outcome("done", {"document_id": doc_id})
async def run_wait(h: Handle) -> Outcome:
    p = h.params
    delta = timedelta(days=float(p.get("days", 0)), hours=float(p.get("hours", 0)), seconds=float(p.get("seconds", 0)))
    if delta <= timedelta(0):
        return Outcome("failed", error="A wait needs days, hours or seconds")
    at = h.now + delta
    return Outcome("waiting", {"until": iso(at)}, wake={"at": iso(at)})
async def run_webhook(h: Handle) -> Outcome:
    from ..services import outbound
    url = str(h.params.get("url") or "")
    try:
        outbound.check_url(url)
    except Exception as e:  # noqa: BLE001
        return Outcome("failed", error=f"That address is not allowed: {getattr(e, 'message', e)}")
    body = {"flow_id": h.flow_id, "step": h.key, "extensyv_id": h.extensyv_id, "data": h.params.get("payload", {})}
    headers = {"Content-Type": "application/json", "X-Extensyv-Idempotency-Key": f"{h.flow_id}:{h.key}",
               "User-Agent": "Extensyv-Flows/1.0"}
    try:
        async with (http_factory() if http_factory else httpx.AsyncClient(timeout=15, follow_redirects=False)) as http:
            r = await http.post(url, content=json.dumps(body, default=str), headers=headers)
    except httpx.HTTPError as e:
        return Outcome("failed", error=f"The call failed: {type(e).__name__}", retry=True)
    if 200 <= r.status_code < 300:
        return Outcome("done", {"status": r.status_code})
    return Outcome("failed", error=f"The receiver answered HTTP {r.status_code}", retry=r.status_code >= 500)
async def run_spawn_extensyv(h: Handle) -> Outcome:
    """Open a follow-up Extensyv for the same people. Mandates are not copied: each person confirms their own again."""
    from ..services import guests, extensyvs
    p = h.params
    start = h.now + timedelta(days=float(p.get("in_days", 0)), hours=1)
    with session_scope() as s:
        m = s.get(Extensyv, h.extensyv_id)
        people = s.exec(select(Mandate).where(Mandate.extensyv_id == h.extensyv_id)).all()
        invitees = [{"user_id": x.user_id, "authority_level": "consulted"} for x in people
                    if x.user_id != m.owner_id and not guests.is_guest_user(s, h.org_id, x.user_id)]
        title = str(p.get("title") or f"Follow-up: {m.title}")[:200]
        spec = {"title": title, "description": str(p.get("objective") or ""), "decision_type": "approval",
                "options": [{"id": "keep", "label": "Keep going as planned"}, {"id": "adjust", "label": "Adjust the plan"},
                            {"id": "stop", "label": "Stop"}], "decider_id": m.owner_id}
        new = extensyvs.create_extensyv(s, h.org_id, m.owner_id, title=title, objective=str(p.get("objective") or ""),
                                    constraint_list=m.constraints, start_time=start, duration_minutes=30,
                                    invitees=invitees, decision_specs=[spec], fmt="decision")
        new_id = new.id
    return Outcome("done", {"extensyv_id": new_id})
# ----------------------------------------------------------------------------------------------- built-in follow-ups
def _refs(h: Handle, key: str, default: list[str]) -> list[str]:
    """People named in a param (participants, owner, decider, user ids) as user ids. Addresses outside the Extensyv are refused:
    these follow-ups are for the people of the Extensyv."""
    refs = h.params.get(key) or default
    if not isinstance(refs, list):
        raise Invalid(f"{key} must be a list")
    users, outside = resolve_people((h.extensyv_id, h.extensyv_owner_id, h.decision_id), [str(r) for r in refs])
    if outside:
        raise Invalid(f"{key} may name only people of this Extensyv")
    return users
def _days(h: Handle, key: str = "closes_in_days") -> datetime:
    v = h.params.get(key)
    return h.now + timedelta(days=float(v)) if v is not None else due(h, 7)
async def run_poll(h: Handle) -> Outcome:
    """Ask the people of the Extensyv a question. They vote on their own screens; the step is done when the poll closes."""
    with session_scope() as s:
        open_one = s.exec(select(Poll).where(Poll.flow_step_id == h.step_id, Poll.status == "open")).first()
        if open_one is not None:  # a retry never opens a second poll while one is running
            return Outcome("awaiting_human", {"poll_id": open_one.id}, due_at=open_one.closes_at)
        p = h.params
        try:
            poll = polls.create(
                s, extensyv_id=h.extensyv_id, actor_id=h.extensyv_owner_id, title=h.title, detail=str(p.get("detail") or ""),
                kind=p.get("kind", "single"), options=p.get("options"), max_choices=int(p.get("max_choices", 1)),
                secret=bool(p.get("secret", False)), allow_change=bool(p.get("allow_change", True)),
                show_progress=bool(p.get("show_progress", False)), auto_close=bool(p.get("auto_close", True)),
                rule=p.get("rule", "plurality"), threshold=p.get("threshold"), quorum=int(p.get("quorum", 0)),
                voters=_refs(h, "voters", ["participants"]), closes_at=_days(h), flow_step_id=h.step_id)
        except (Invalid, Conflict, Forbidden, NotFound) as e:
            return Outcome("failed", error=e.message)
        return Outcome("awaiting_human", {"poll_id": poll.id}, due_at=poll.closes_at)
async def run_course(h: Handle) -> Outcome:
    """Assign a course (lessons, a quiz, grading) to the people of the Extensyv and publish it. The step is done when every
    learner has passed, failed or run out of time and nothing waits for a grader."""
    with session_scope() as s:
        existing = s.exec(select(Course).where(Course.flow_step_id == h.step_id,
                                                Course.status.in_(["draft", "published"]))).first()
        if existing is not None:
            return Outcome("awaiting_human", {"course_id": existing.id}, due_at=existing.due_at)
        p = h.params
        try:
            course = courses.create_published(
                s, extensyv_id=h.extensyv_id, actor_id=h.extensyv_owner_id, title=str(p.get("title") or h.title),
                summary=str(p.get("summary") or ""), modules=p.get("modules") or [], questions=p.get("questions") or [],
                pass_percent=int(p.get("pass_percent", 70)), max_attempts=int(p.get("max_attempts", 3)),
                require_modules=bool(p.get("require_modules", True)), reveal=p.get("reveal", "after_pass"),
                learners=_refs(h, "learners", []) if p.get("learners")
                else [u for u in _participants(h.extensyv_id) if u != h.extensyv_owner_id],
                graders=_refs(h, "graders", []) if p.get("graders") else [], due_at=_days(h, "due_in_days"),
                flow_step_id=h.step_id)
        except (Invalid, Conflict, Forbidden, NotFound) as e:
            return Outcome("failed", error=e.message)
        return Outcome("awaiting_human", {"course_id": course.id}, due_at=course.due_at)
async def run_signature(h: Handle) -> Outcome:
    """Ask named people to sign a document. Each signs on their own screen; the step is done when every signer has."""
    with session_scope() as s:
        open_one = s.exec(select(SignatureRequest).where(
            SignatureRequest.flow_step_id == h.step_id, SignatureRequest.status == "open")).first()
        if open_one is not None:
            return Outcome("awaiting_human", {"signature_request_id": open_one.id}, due_at=open_one.due_at)
        p = h.params
        try:
            req = signatures.create(
                s, extensyv_id=h.extensyv_id, actor_id=h.extensyv_owner_id, title=h.title, body=str(p.get("body") or "") or None,
                source=p.get("source", "text"), signers=_refs(h, "signers", ["decider"]), ordered=bool(p.get("ordered", False)),
                due_at=_days(h, "due_in_days"), flow_step_id=h.step_id)
        except (Invalid, Conflict, Forbidden, NotFound) as e:
            return Outcome("failed", error=e.message)
        return Outcome("awaiting_human", {"signature_request_id": req.id}, due_at=req.due_at)
# ----------------------------------------------------------------------------------------------- registry
KINDS: dict[str, Kind] = {k.name: k for k in [
    Kind("action_item", run_action_item, "flow.step.action_item", human=True, summary="A task for a person"),
    Kind("tracker_ticket", run_tracker_ticket, "flow.step.tracker_ticket", human=True,
         summary="A task mirrored to the tracker"),
    Kind("approval", run_human_question, "flow.step.approval", human=True, summary="A person approves or rejects"),
    Kind("check", run_human_question, "flow.step.check", human=True, summary="A person confirms an outcome"),
    Kind("poll", run_poll, "flow.step.poll", human=True, builtin=True, summary="Put a question to the people"),
    Kind("course", run_course, "flow.step.course", human=True, builtin=True, summary="Assign a course with grading"),
    Kind("signature", run_signature, "flow.step.signature", human=True, builtin=True, reserved_class="sign_document",
         summary="Ask people to sign a document"),
    Kind("draft_document", run_draft_document, "flow.step.draft_document", summary="An agent drafts a document"),
    Kind("notify", run_notify, "flow.step.notify", summary="Tell people"),
    Kind("calendar_event", run_calendar_event, "flow.step.calendar_event", summary="Book a meeting"),
    Kind("publish_minutes", run_publish_minutes, "flow.step.publish_minutes", summary="File the minutes"),
    Kind("wait", run_wait, "flow.step.wait", summary="Wait for a time"),
    Kind("webhook", run_webhook, "flow.step.webhook", summary="Call another system"),
    Kind("spawn_extensyv", run_spawn_extensyv, "flow.step.spawn_extensyv", summary="Open a follow-up Extensyv"),
]}
BUILTIN_KINDS = frozenset(k.name for k in KINDS.values() if k.builtin)
NOTIFY_EXTERNAL = "flow.step.notify_external"
def reserved_capability(class_id: str) -> str:
    return f"flow.step.reserved.{class_id}"
def _declare() -> None:
    for k in KINDS.values():
        if k.name == "webhook":
            capabilities.register(k.capability, ["production_change"])
        else:
            capabilities.register_unreserved(k.capability)
    capabilities.register(NOTIFY_EXTERNAL, ["send_external_message"])
    for c in registry.REGISTRY.values():
        if not c.floor:
            capabilities.register(reserved_capability(c.id), [c.id])
_declare()
def capability_for(kind: str, params: dict[str, Any], *, has_outside_recipients: bool = False) -> str:
    """The capability the gate evaluates for this step."""
    k = KINDS[kind]
    if k.reserved_class:
        return reserved_capability(k.reserved_class)
    if k.human and params.get("reserved_class"):
        return reserved_capability(params["reserved_class"])
    if kind == "notify" and has_outside_recipients:
        return NOTIFY_EXTERNAL
    return k.capability
OWNER_RE = re.compile(r"^(owner|decider|participants|role:[A-Za-z0-9_-]{1,40}|[A-Za-z0-9_.@-]{1,80})$")
def validate_step(spec: dict[str, Any], known_keys: set[str]) -> None:
    """Raise ValueError when a step spec is malformed. Unknown kinds, bad keys and dependencies are refused."""
    key, kind = spec.get("key"), spec.get("kind")
    if not isinstance(key, str) or not KEY_RE.match(key):
        raise ValueError(f"step key {key!r} must be lower-case letters, digits and underscores")
    if kind not in KINDS:
        raise ValueError(f"step {key}: unknown kind {kind!r}")
    params = spec.get("params") or {}
    if not isinstance(params, dict):
        raise ValueError(f"step {key}: params must be an object")
    rc = params.get("reserved_class")
    if rc is not None:
        c = registry.get(rc)
        if c is None or c.floor:
            raise ValueError(f"step {key}: {rc!r} is not a class a step can carry")
        if not KINDS[kind].human:
            raise ValueError(f"step {key}: only a human step can carry a reserved class")
    for dep in spec.get("depends_on") or []:
        if dep not in known_keys:
            raise ValueError(f"step {key} depends on unknown step {dep!r}")
        if dep == key:
            raise ValueError(f"step {key} depends on itself")
    if not OWNER_RE.match(str(spec.get("owner") or "owner")):
        raise ValueError(f"step {key}: owner {spec.get('owner')!r} is not valid")
    if kind == "webhook" and "url" not in params:
        raise ValueError(f"step {key}: a webhook step needs a url")
    if kind == "wait" and not any(k in params for k in ("days", "hours", "seconds")):
        raise ValueError(f"step {key}: a wait step needs days, hours or seconds")
    if kind == "poll" and params.get("kind", "single") != "approval" and not (isinstance(params.get("options"), list)
                                                                           and 2 <= len(params["options"]) <= 12):
        raise ValueError(f"step {key}: a poll needs 2 to 12 options (or kind approval)")
    if kind == "course" and not (params.get("modules") or params.get("questions")):
        raise ValueError(f"step {key}: a course step needs modules or questions")
    if kind == "signature" and not (params.get("body") or params.get("source") == "minutes"):
        raise ValueError(f"step {key}: a signature step needs a body or source minutes")
def check_acyclic(steps: list[dict[str, Any]]) -> None:
    """Raise ValueError on a cycle or duplicate key."""
    keys = [s["key"] for s in steps]
    if len(keys) != len(set(keys)):
        raise ValueError("step keys must be unique")
    deps = {s["key"]: list(s.get("depends_on") or []) for s in steps}
    state: dict[str, int] = {}
    def visit(k: str) -> None:
        if state.get(k) == 1:
            raise ValueError(f"the steps form a cycle at {k!r}")
        if state.get(k) == 2:
            return
        state[k] = 1
        for d in deps[k]:
            visit(d)
        state[k] = 2
    for k in keys:
        visit(k)
