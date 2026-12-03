"""The gate: code that decides whether software may act, before it acts.
    result = await gate.check("flow.step.send_message", org_id=..., user_ids=[owner, assignee], context="Tell Acme ...")
    result.status   "allowed" | "held" | "denied"
`denied`  a floor class: software has no path to it (deciding, voting, changing or locking a mandate).
`held`    at least one person's effective list covers a class or a rule that matches. A person must do it
          (`human_does`) or approve the exact step (`human_authorizes`) and the caller must not run it before then.
`allowed` nothing is reserved. The caller may run it.
An undeclared capability raises `UndeclaredCapability`. There is no default-allow.
"""
from __future__ import annotations
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any
from sqlmodel import Session
from .. import tenancy
from ..db import session_scope
from . import capabilities, judge, registry, service
from .errors import UndeclaredCapability  # noqa: F401 - re-exported for callers
ALLOWED, HELD, DENIED = "allowed", "held", "denied"
@dataclass(frozen=True)
class Match:
    source: str  # floor | org | personal | rule
    class_id: str | None
    entry_id: str | None
    user_id: str | None  # whose list matched (None for floor and organization entries)
    reason: str
    def out(self) -> dict[str, Any]:
        return {"source": self.source, "class_id": self.class_id, "entry_id": self.entry_id, "user_id": self.user_id,
                "reason": self.reason}
@dataclass(frozen=True)
class GateResult:
    status: str
    capability: str
    classes: tuple[str, ...]
    matches: tuple[Match, ...] = field(default_factory=tuple)
    modes: tuple[str, ...] = ()  # how a person may satisfy a hold
    @property
    def allowed(self) -> bool:
        return self.status == ALLOWED
    def out(self) -> dict[str, Any]:
        return {"status": self.status, "capability": self.capability, "classes": list(self.classes),
                "matches": [m.out() for m in self.matches], "modes": list(self.modes)}
def _class_matches(s: Session, org_id: str, classes: Sequence[str], user_ids: Sequence[str]) -> list[Match]:
    relaxed = service.relaxed_classes(s, org_id)
    out: list[Match] = []
    for cid in classes:
        if cid not in relaxed:
            out.append(Match("org", cid, None, None, f"{registry.REGISTRY[cid].label} is reserved in this organization"))
        for uid in user_ids:
            entry = service.personal_classes(s, org_id, uid).get(cid)
            if entry:
                out.append(Match("personal", cid, entry, uid, f"{registry.REGISTRY[cid].label} is on a personal list"))
    return out
async def check(capability: str, *, org_id: str, user_ids: Sequence[str], context: str = "", llm: Any = None,
                s: Session | None = None) -> GateResult:
    """Evaluate one capability for the people it acts for (the Extensyv owner, the step's owner, ...).
    `context` is a plain description of what is about to happen. Rules in words are judged against it. When a rule
    exists and there is no context to read, the rule applies (a thing nobody can describe is not safe to run)."""
    classes = capabilities.classes_of(capability)  # raises UndeclaredCapability
    if capabilities.is_readonly(capability):  # changes nothing: nothing to reserve
        return GateResult(ALLOWED, capability, ())
    floor = [c for c in classes if registry.is_floor(c)]
    if floor:
        return GateResult(DENIED, capability, classes,
                          tuple(Match("floor", c, None, None, f"{registry.REGISTRY[c].label} is only ever done by a "
                                                              "person, through its own path") for c in floor))
    users = list(dict.fromkeys(user_ids))
    def load(sess: Session) -> tuple[list[Match], list[service.Rule]]:
        matches = _class_matches(sess, org_id, classes, users)
        rules = service.org_rules(sess, org_id)
        for uid in users:
            rules += service.personal_rules(sess, org_id, uid)
        return matches, rules
    if s is not None:
        matches, rules = load(s)
    else:
        with tenancy.as_tenant(org_id), session_scope() as sess:
            matches, rules = load(sess)
    context = (context or "").strip()
    if rules and not context:
        matches += [Match("rule", None, r.entry_id, r.user_id, "There is no description of the step to judge")
                    for r in rules]
    elif rules:
        subject = {"action": ", ".join(registry.REGISTRY[c].label for c in classes) or "Do something", "step": context}
        verdicts = await judge.judge(rules, subject, llm)
        matches += [Match("rule", None, r.entry_id, r.user_id, verdicts[r.entry_id].reason)
                    for r in rules if verdicts[r.entry_id].applies]
    if not matches:
        return GateResult(ALLOWED, capability, classes)
    # a rule in words can cover a step that has no reserved class: then a person may do it or approve the exact step
    modes = registry.allowed_modes(classes) if classes else registry.MODES
    return GateResult(HELD, capability, classes, tuple(matches), modes)
