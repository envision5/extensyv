"""Reading and changing the "never without me" lists. Every change is audited (without the text of a rule).
Effective list for a person = floor classes (code) + every shipped class the organization has not relaxed + the
organization's rules in words + the person's own classes and rules.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Any
from sqlmodel import Session, select
from .. import crypto
from ..models import ReservedEntry
from ..services import audit
from ..services.errors import Conflict, Invalid, NotFound
from ..util import iso, utcnow
from . import registry
from .errors import FloorEntry, NotYours, UnknownClass
MAX_RULE_CHARS = 500
MIN_RULE_CHARS = 3
MAX_PERSONAL_ENTRIES = 50
MAX_ORG_RULES = 100
@dataclass(frozen=True)
class Rule:
    """A reserved rule in words, ready to be judged."""
    entry_id: str
    tier: str  # org | personal
    user_id: str | None
    text: str
# ----------------------------------------------------------------------------------------------- reading
def _active(s: Session, org_id: str, tier: str, user_id: str | None = None) -> list[ReservedEntry]:
    q = select(ReservedEntry).where(ReservedEntry.org_id == org_id, ReservedEntry.tier == tier,
                                    ReservedEntry.removed_at.is_(None))  # type: ignore[union-attr]
    if user_id is not None:
        q = q.where(ReservedEntry.user_id == user_id)
    return list(s.exec(q.order_by(ReservedEntry.created_at)).all())
def relaxed_classes(s: Session, org_id: str) -> set[str]:
    return {e.class_id for e in _active(s, org_id, "org") if e.effect == "relax" and e.class_id}
def org_rules(s: Session, org_id: str) -> list[Rule]:
    return [Rule(e.id, "org", None, e.rule_text) for e in _active(s, org_id, "org")
            if e.effect == "require" and e.rule_text]
def personal_classes(s: Session, org_id: str, user_id: str) -> dict[str, str]:
    """class id -> entry id, for the person's own class entries."""
    return {e.class_id: e.id for e in _active(s, org_id, "personal", user_id) if e.class_id}
def personal_rules(s: Session, org_id: str, user_id: str) -> list[Rule]:
    out = []
    for e in _active(s, org_id, "personal", user_id):
        if e.rule_sealed:
            text = crypto.open_sealed(e.rule_sealed)
            if isinstance(text, str) and text != crypto.ERASED:  # an erased person's rule cannot be read: skip it
                out.append(Rule(e.id, "personal", user_id, text))
    return out
def class_is_on_for_org(s: Session, org_id: str, class_id: str) -> bool:
    return registry.is_floor(class_id) or class_id not in relaxed_classes(s, org_id)
def view(s: Session, org_id: str, user_id: str) -> dict[str, Any]:
    """What the person sees: each class with its state, and their own and the organization's rules."""
    relaxed = relaxed_classes(s, org_id)
    mine = personal_classes(s, org_id, user_id)
    relax_entry = {e.class_id: e.id for e in _active(s, org_id, "org") if e.effect == "relax"}
    classes = []
    for c in registry.REGISTRY.values():
        if c.floor:
            state, on = "floor", True
        elif c.id in mine:
            state, on = "personal", True  # the person's own entry (also meaningful when the org relaxed the class)
        elif c.id in relaxed:
            state, on = "relaxed", False
        else:
            state, on = "org", True
        classes.append({"id": c.id, "label": c.label, "description": c.description, "modes": list(c.modes),
                        "state": state, "on": on, "floor": c.floor,
                        "removable_by_me": c.id in mine, "personal_entry_id": mine.get(c.id),
                        "org_relaxed": c.id in relaxed, "org_relax_entry_id": relax_entry.get(c.id)})
    return {"classes": classes,
            "my_rules": [{"id": r.entry_id, "text": r.text} for r in personal_rules(s, org_id, user_id)],
            "org_rules": [{"id": r.entry_id, "text": r.text} for r in org_rules(s, org_id)]}
def entry_out(e: ReservedEntry, *, with_rule: bool) -> dict[str, Any]:
    rule = e.rule_text if e.tier == "org" else (crypto.open_sealed(e.rule_sealed) if with_rule else None)
    return {"id": e.id, "tier": e.tier, "effect": e.effect, "class_id": e.class_id, "rule": rule,
            "created_at": iso(e.created_at), "removed_at": iso(e.removed_at)}
# ----------------------------------------------------------------------------------------------- validation
def _clean_rule(text: str) -> str:
    text = " ".join((text or "").split())
    if not (MIN_RULE_CHARS <= len(text) <= MAX_RULE_CHARS):
        raise Invalid(f"A rule needs {MIN_RULE_CHARS} to {MAX_RULE_CHARS} characters")
    return text
def _class(class_id: str) -> registry.ActionClass:
    c = registry.get(class_id)
    if c is None:
        raise UnknownClass(class_id)
    return c
def _log(org_id: str, event: str, actor_id: str, entry: ReservedEntry, ip: str | None = None) -> None:
    """The audit log says that something changed and for whom, never what a rule says."""
    payload: dict[str, Any] = {"tier": entry.tier, "effect": entry.effect, "user_id": entry.user_id}
    if entry.class_id:
        payload["class_id"] = entry.class_id
    else:
        payload["rule"] = True
    audit.record(org_id, event, actor_id, target_id=entry.id, payload=payload, ip=ip)
# ----------------------------------------------------------------------------------------------- a person's list
def add_personal_class(s: Session, org_id: str, user_id: str, class_id: str, ip: str | None = None) -> ReservedEntry:
    _class(class_id)
    if registry.is_floor(class_id):
        raise FloorEntry(class_id)
    if class_is_on_for_org(s, org_id, class_id):
        raise Conflict("This is already reserved for everyone in the organization")
    if class_id in personal_classes(s, org_id, user_id):
        raise Conflict("Already on your list")
    return _add_personal(s, org_id, user_id, ReservedEntry(
        org_id=org_id, tier="personal", user_id=user_id, class_id=class_id, created_by=user_id), ip)
def add_personal_rule(s: Session, org_id: str, user_id: str, text: str, ip: str | None = None) -> ReservedEntry:
    text = _clean_rule(text)
    return _add_personal(s, org_id, user_id, ReservedEntry(
        org_id=org_id, tier="personal", user_id=user_id, rule_sealed=crypto.seal(user_id, text),
        created_by=user_id), ip)
def _add_personal(s: Session, org_id: str, user_id: str, e: ReservedEntry, ip: str | None) -> ReservedEntry:
    if len(_active(s, org_id, "personal", user_id)) >= MAX_PERSONAL_ENTRIES:
        raise Conflict(f"A list holds at most {MAX_PERSONAL_ENTRIES} entries")
    s.add(e)
    s.commit()
    _log(org_id, "reserved_entry_added", user_id, e, ip)
    return e
def remove_personal(s: Session, org_id: str, user_id: str, entry_id: str, ip: str | None = None) -> ReservedEntry:
    e = s.get(ReservedEntry, entry_id)
    if e is None or e.org_id != org_id or e.removed_at is not None:
        raise NotFound("Entry not found")
    if e.tier != "personal" or e.user_id != user_id:
        raise NotYours("You can only remove entries you added yourself")
    e.removed_at, e.removed_by = utcnow(), user_id
    s.add(e)
    s.commit()
    _log(org_id, "reserved_entry_removed", user_id, e, ip)
    return e
# ----------------------------------------------------------------------------------------------- the organization's list
def relax_class(s: Session, org_id: str, admin_id: str, class_id: str, ip: str | None = None) -> ReservedEntry:
    """Switch off one shipped class for the whole organization. Floor classes cannot be relaxed."""
    _class(class_id)
    if registry.is_floor(class_id):
        raise FloorEntry(class_id)
    if class_id in relaxed_classes(s, org_id):
        raise Conflict("Already relaxed")
    e = ReservedEntry(org_id=org_id, tier="org", effect="relax", class_id=class_id, created_by=admin_id)
    s.add(e)
    s.commit()
    _log(org_id, "reserved_class_relaxed", admin_id, e, ip)
    return e
def add_org_rule(s: Session, org_id: str, admin_id: str, text: str, ip: str | None = None) -> ReservedEntry:
    text = _clean_rule(text)
    if len(org_rules(s, org_id)) >= MAX_ORG_RULES:
        raise Conflict(f"An organization list holds at most {MAX_ORG_RULES} rules")
    e = ReservedEntry(org_id=org_id, tier="org", effect="require", rule_text=text, created_by=admin_id)
    s.add(e)
    s.commit()
    _log(org_id, "reserved_entry_added", admin_id, e, ip)
    return e
def remove_org_entry(s: Session, org_id: str, admin_id: str, entry_id: str, ip: str | None = None) -> ReservedEntry:
    """Remove an organization rule, or reinstate a relaxed class (removing its `relax` entry)."""
    e = s.get(ReservedEntry, entry_id)
    if e is None or e.org_id != org_id or e.removed_at is not None or e.tier != "org":
        raise NotFound("Entry not found")
    e.removed_at, e.removed_by = utcnow(), admin_id
    s.add(e)
    s.commit()
    _log(org_id, "reserved_class_reinstated" if e.effect == "relax" else "reserved_entry_removed", admin_id, e, ip)
    return e
def export_for(s: Session, org_id: str, user_id: str) -> list[dict[str, Any]]:
    """A person's own entries for their data export, rules opened."""
    rows = s.exec(select(ReservedEntry).where(ReservedEntry.org_id == org_id, ReservedEntry.tier == "personal",
                                              ReservedEntry.user_id == user_id)).all()
    return [entry_out(e, with_rule=True) for e in rows]
