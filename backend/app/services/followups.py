"""What polls, courses and signatures share: who may take part, tamper-evident hashes, notices and the change event.
Built-in follow-up actions are done by people. Nothing in this package casts a vote, answers a quiz, grades on its own or
signs: each of those is a function that takes the person's own id and is reached only from a signed-in request
(`tests/test_followups.py` scans the agent and orchestrator code for any path to it)."""
from __future__ import annotations
import hashlib
import json
from collections.abc import Iterable
from typing import Any
from sqlmodel import Session, select
from ..events import hub
from ..models import Mandate, Extensyv, User
from ..orchestrator.authority import AuthorityError
from ..util import to_utc, utcnow
from . import hooks, notify
from .errors import Conflict, Invalid, NotFound
MAX_PEOPLE = 200
def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, default=str)
def digest(value: Any) -> str:
    """sha256 of the canonical JSON of `value`."""
    return hashlib.sha256(canonical(value).encode()).hexdigest()
def text_hash(text: str) -> str:
    """sha256 of a document's text with line endings and trailing space normalised, so the same words always hash alike."""
    norm = "\n".join(line.rstrip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")).strip()
    return hashlib.sha256(norm.encode()).hexdigest()
# ----------------------------------------------------------------------------------------------- the Extensyv
def get_extensyv(s: Session, extensyv_id: str) -> Extensyv:
    m = s.get(Extensyv, extensyv_id)
    if m is None:
        raise NotFound("Extensyv not found")
    return m
def require_actionable(m: Extensyv) -> None:
    """Follow-ups belong to an Extensyv that has started. A shadow Extensyv is never acted on."""
    if m.shadow:
        raise Conflict("A shadow Extensyv is never acted on, so it takes no follow-ups")
    if m.status not in ("running", "closed"):
        raise Conflict("Start the Extensyv before adding follow-ups")
def for_owner(s: Session, extensyv_id: str, actor_id: str, action: str) -> Extensyv:
    """The Extensyv, when `actor_id` is its owner and it can take follow-ups."""
    m = get_extensyv(s, extensyv_id)
    if actor_id != m.owner_id:
        raise AuthorityError(actor_id, action, "only the owner of this Extensyv can do that")
    require_actionable(m)
    return m
def participants(s: Session, extensyv_id: str) -> list[str]:
    """Active people who take part in the Extensyv, in the order they joined."""
    ids = list(s.exec(select(Mandate.user_id).where(Mandate.extensyv_id == extensyv_id).order_by(Mandate.created_at)).all())
    if not ids:
        return []
    active = set(s.exec(select(User.id).where(User.id.in_(ids), User.status == "active")).all())
    return [i for i in dict.fromkeys(ids) if i in active]
def people(s: Session, m: Extensyv, refs: Iterable[str] | None, *, default: str = "participants") -> list[str]:
    """User ids for refs such as "participants", "owner" or a user id. Only people of the Extensyv are accepted, so a
    follow-up cannot reach anyone outside it. Raises Invalid for a name that is not a participant."""
    members = participants(s, m.id)
    wanted = list(refs) if refs else [default]
    out: list[str] = []
    for ref in wanted:
        ref = str(ref)
        if ref == "participants":
            out += members
        elif ref == "owner":
            out.append(m.owner_id)
        elif ref in members:
            out.append(ref)
        else:
            raise Invalid(f"{ref} does not take part in this Extensyv")
    out = list(dict.fromkeys(out))
    if len(out) > MAX_PEOPLE:
        raise Invalid(f"At most {MAX_PEOPLE} people")
    return out
def names(s: Session, ids: Iterable[str | None]) -> dict[str, str]:
    wanted = {i for i in ids if i}
    return {u.id: u.name for u in s.exec(select(User).where(User.id.in_(wanted))).all()} if wanted else {}
def clean_text(value: Any, field: str, limit: int, *, required: bool = False) -> str:
    if value is None:
        value = ""
    if not isinstance(value, str):
        raise Invalid(f"{field} must be text")
    value = value.strip()
    if required and not value:
        raise Invalid(f"{field} is required")
    if len(value) > limit:
        raise Invalid(f"{field} is longer than {limit} characters")
    return value
def future(value: Any, field: str) -> Any:
    """A deadline must lie in the future."""
    if value is None:
        return None
    value = to_utc(value)
    if value <= utcnow():
        raise Invalid(f"{field} must be in the future")
    return value
# ----------------------------------------------------------------------------------------------- telling people
def tell(s: Session, m: Extensyv, user_ids: Iterable[str], subject: str, body: str, tab: str = "followups") -> None:
    """E-mail the people a follow-up needs (a link to the Extensyv's follow-ups; no ballots, answers or text of a document)."""
    users = s.exec(select(User).where(User.id.in_(set(user_ids) or {""}), User.status == "active")).all()
    link = notify._link(f"/extensyvs/{m.id}/{tab}")
    for u in users:
        notify.enqueue(u.email, subject[:200], f"{body}\n{link}\n", m.org_id)
def changed(kind: str, entity_id: str, extensyv_id: str, flow_step_id: str | None = None, **extra: Any) -> None:
    """Tell open screens, and the flow engine when a flow step owns this follow-up."""
    hub.publish({"type": "followup_updated", "kind": kind, "id": entity_id, **extra}, extensyv_id)
    hooks.emit("followup_changed", kind=kind, entity_id=entity_id, extensyv_id=extensyv_id, flow_step_id=flow_step_id)
