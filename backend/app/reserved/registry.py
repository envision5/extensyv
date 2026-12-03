"""The classes of action that software never takes on its own.
A class is a stable id. Code that can change the world declares which classes it touches (`capabilities.py`) and the
gate (`gate.py`) holds it for a person when the person's effective list includes one. Three tiers make the list:
  floor     in this file, `floor=True`. Nobody can remove it: it protects the product promise "only people decide".
  org       every other class is on for every organization. Only an admin can relax one (audited).
  personal  a class or a rule in words that one person adds for themselves, and may remove again.
A floor class is never "held for approval". Software has no path to it at all: a decision closes through a card, a vote
or a takeover, and a mandate changes through the person's own request.
"""
from __future__ import annotations
from dataclasses import dataclass
HUMAN_DOES = "human_does"  # a person performs it outside Extensyv and records that it is done
HUMAN_AUTHORIZES = "human_authorizes"  # a person approves the exact step, then the system performs it
MODES = (HUMAN_DOES, HUMAN_AUTHORIZES)
@dataclass(frozen=True)
class ActionClass:
    id: str
    label: str  # English, for logs and the audit log; the UI translates by id (locales/*/reserved.json)
    description: str
    modes: tuple[str, ...]  # how a person may satisfy a hold. Empty for floor classes.
    floor: bool = False
def _c(id_: str, label: str, description: str, *modes: str, floor: bool = False) -> ActionClass:
    return ActionClass(id_, label, description, tuple(modes), floor)
_CLASSES = [
    _c("decide", "Make a decision", "Choose an option for a decision. Only the decider does.", floor=True),
    _c("vote", "Cast a vote", "Vote on someone's behalf.", floor=True),
    _c("change_mandate", "Change a mandate", "Edit what a person told their agent.", floor=True),
    _c("lock_or_unlock_mandate", "Lock or unlock a mandate", "Lock a mandate, or reopen a locked one.", floor=True),
    _c("authorize_payment", "Authorize a payment", "Release money.", HUMAN_DOES),
    _c("approve_spend", "Approve spending", "Approve a budget or a purchase request.", HUMAN_DOES),
    _c("sign_document", "Sign something", "Sign, countersign or e-sign a document.", HUMAN_DOES),
    _c("commit_contract_terms", "Commit to contract terms", "Accept or send binding terms.",
       HUMAN_DOES, HUMAN_AUTHORIZES),
    _c("send_external_message", "Send a message outside the organization", "E-mail, chat or post to someone outside.",
       HUMAN_DOES, HUMAN_AUTHORIZES),
    _c("share_confidential_externally", "Share confidential material outside",
       "Send or publish internal material to someone outside.", HUMAN_DOES, HUMAN_AUTHORIZES),
    _c("grant_access", "Grant access", "Give a person or system access to data or tools.",
       HUMAN_DOES, HUMAN_AUTHORIZES),
    _c("delete_data", "Delete data", "Remove records, files or accounts.", HUMAN_DOES, HUMAN_AUTHORIZES),
    _c("personnel_action", "Take a personnel action", "Hire, fire, promote, discipline or change pay.", HUMAN_DOES),
    _c("legal_or_regulatory_filing", "Make a legal or regulatory filing", "File with a court, regulator or authority.",
       HUMAN_DOES),
    _c("production_change", "Change a production system", "Deploy, migrate or change a live system.",
       HUMAN_DOES, HUMAN_AUTHORIZES),
]
REGISTRY: dict[str, ActionClass] = {c.id: c for c in _CLASSES}
FLOOR: frozenset[str] = frozenset(c.id for c in _CLASSES if c.floor)
def get(class_id: str) -> ActionClass | None:
    return REGISTRY.get(class_id)
def require(class_id: str) -> ActionClass:
    from .errors import UnknownClass
    c = REGISTRY.get(class_id)
    if c is None:
        raise UnknownClass(class_id)
    return c
def is_floor(class_id: str) -> bool:
    return class_id in FLOOR
def allowed_modes(class_ids: list[str] | tuple[str, ...]) -> tuple[str, ...]:
    """The ways a person may satisfy a hold that covers all `class_ids`: the modes every class allows.
    `human_does` is allowed by every non-floor class, so a hold can always be satisfied by a person doing the thing."""
    sets = [set(REGISTRY[c].modes) for c in class_ids if c in REGISTRY and not REGISTRY[c].floor]
    common = set.intersection(*sets) if sets else {HUMAN_DOES}
    return tuple(m for m in MODES if m in common) or (HUMAN_DOES,)
