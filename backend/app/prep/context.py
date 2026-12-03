"""What the prep assistant reads for one person before it asks anything. Everything here is something that person could
already see: the Extensyv as every invitee sees it, their own role, the documents they may open, how the organization decided
similar questions before (only decisions they took part in), and their own earlier mandates. Their mail and calendar are
read only when they connected them and opted in for this Extensyv (see `mail.py`).
Nothing read here is stored by the session except the id and title of each source, sealed with the person's key."""
from __future__ import annotations
import re
from typing import Any
from sqlmodel import Session, select
from ..models import Commitment, Decision, Mandate, Extensyv, Membership, User
from ..orchestrator import constraints
from ..services import knowledge
from ..util import iso
MAX_DOCS = 5
MAX_PAST = 5
MAX_MANDATES = 3
def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]{3,}", text.lower()))
def gather(s: Session, extensyv: Extensyv, user_id: str, excluded: set[str] | None = None, extra: list[dict[str, Any]] | None = None
           ) -> dict[str, Any]:
    """The briefing: facts for the plan, and `sources`, the list the person sees and can remove from."""
    excluded = excluded or set()
    user = s.get(User, user_id)
    mem = s.exec(select(Membership).where(Membership.org_id == extensyv.org_id, Membership.user_id == user_id)).first()
    mandate = s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv.id, Mandate.user_id == user_id)).first()
    decisions = list(s.exec(select(Decision).where(Decision.extensyv_id == extensyv.id).order_by(Decision.created_at)).all())
    people = []
    for m in s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv.id)).all():
        u = s.get(User, m.user_id)
        people.append({"name": u.name if u else m.user_id, "title": u.title if u else "", "authority": m.authority_level,
                       "you": m.user_id == user_id})
    briefing: dict[str, Any] = {
        "extensyv": {"title": extensyv.title, "objective": extensyv.objective, "agenda": extensyv.agenda,
                   "start_time": iso(extensyv.start_time)},
        "decisions": [{"id": d.id, "title": d.title, "description": d.description, "type": d.decision_type,
                       "options": [{k: v for k, v in o.items() if k in ("id", "label", "detail", "amount", "term_months")}
                                   for o in d.options]} for d in decisions],
        "constraints": [c.label for c in constraints.parse(extensyv.constraints)],
        "you": {"name": user.name if user else user_id, "title": user.title if user else "",
                "role": mem.role if mem else "member", "functional_roles": list(mem.functional_roles) if mem else [],
                "authority": mandate.authority_level if mandate else "consulted"},
        "people": people, "documents": [], "past": [], "previous_mandates": [],
    }
    sources: list[dict[str, Any]] = [
        {"id": "extensyv", "kind": "extensyv", "title": extensyv.title, "always": True},
        {"id": "role", "kind": "role", "title": f"{briefing['you']['title'] or briefing['you']['role']}", "always": True}]
    query = " ".join([extensyv.title, extensyv.objective] + [d.title for d in decisions])
    for hit in knowledge.search(s, org_id=extensyv.org_id, user_id=user_id, query=query, limit=MAX_DOCS, extensyv_id=extensyv.id,
                                include_own=True):
        sid = f"doc:{hit['document_id']}"
        sources.append({"id": sid, "kind": "document", "title": hit["filename"]})
        if sid not in excluded:
            briefing["documents"].append({"id": sid, "title": hit["filename"], "excerpt": hit["excerpt"]})
    mine = set(s.exec(select(Mandate.extensyv_id).where(Mandate.user_id == user_id)).all()) - {extensyv.id}
    words = _words(query)
    scored = []
    for c, d in s.exec(select(Commitment, Decision).where(Commitment.decision_id == Decision.id,
                                                          Commitment.extensyv_id.in_(mine or {""}))).all():
        text = f"{d.title} {d.description} {c.summary}"
        scored.append((len(words & _words(text)), c, d))
    for score, c, d in sorted(scored, key=lambda x: -x[0])[:MAX_PAST]:
        if not score:
            continue
        sid = f"past:{c.id}"
        sources.append({"id": sid, "kind": "past_decision", "title": d.title})
        if sid not in excluded:
            briefing["past"].append({"id": sid, "decision": d.title, "chosen": c.summary, "terms": c.terms})
    previous = s.exec(select(Mandate, Extensyv).where(Mandate.extensyv_id == Extensyv.id, Mandate.user_id == user_id,
                                                    Mandate.configured == True, Extensyv.id != extensyv.id,  # noqa: E712
                                                    Extensyv.org_id == extensyv.org_id).order_by(Extensyv.created_at.desc())).all()
    for m, mt in previous[:MAX_MANDATES]:
        sid = f"mandate:{m.id}"
        sources.append({"id": sid, "kind": "own_mandate", "title": mt.title})
        if sid not in excluded:
            prefs = m.preferences or {}
            briefing["previous_mandates"].append({
                "id": sid, "extensyv": mt.title, "priorities": list(prefs.get("priorities") or []),
                "red_lines": list(prefs.get("red_lines") or []), "rules": list(m.rules or []),
                "stakes_above": (m.escalation_thresholds or {}).get("stakes_above")})
    for item in extra or []:  # sources the person opted into (mail, calendar) and notes they pasted
        sources.append({"id": item["id"], "kind": item["kind"], "title": item["title"]})
        if item["id"] not in excluded:
            briefing.setdefault(item["kind"] + "s", []).append(item)
    for src in sources:
        src["included"] = src.get("always", False) or src["id"] not in excluded
    return {"briefing": briefing, "sources": sources}
