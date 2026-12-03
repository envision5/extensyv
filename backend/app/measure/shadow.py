"""Shadow mode. A shadow Extensyv deliberates like any other, next to a real meeting or on a past decision, and is never acted on:
no follow-through flow, no "decision made" webhook, and no time counted as returned (the real meeting happened). The owner writes
down what the real meeting decided, once. That record is appended to the ledger and cannot be changed, and it notes whether it was
written before the card existed. The comparison is made from the card the decider was actually shown.
The flag is set when the Extensyv is created (and sits in its `extensyv_created` ledger event), so an Extensyv cannot be relabelled later."""
from __future__ import annotations
from typing import Any
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select
from .. import tenancy
from ..db import session_scope
from ..models import Card, Decision, Extensyv, ShadowComparison
from ..orchestrator.authority import AuthorityError
from ..services import ledger
from ..services import trust
from ..services.errors import Conflict, Invalid, NotFound
def is_shadow(extensyv_id: str | None) -> bool:
    """True for a shadow Extensyv. Fails closed: when the Extensyv cannot be read, nothing may be acted on."""
    if not extensyv_id:
        return False
    try:
        with tenancy.as_tenant(None), session_scope() as s:  # platform lookup: hooks run without a request's tenant
            m = s.get(Extensyv, extensyv_id)
            return True if m is None else bool(m.shadow)
    except Exception:  # noqa: BLE001
        return True
def _decision(s: Session, extensyv: Extensyv, decision_id: str) -> Decision:
    d = s.get(Decision, decision_id)
    if d is None or d.extensyv_id != extensyv.id:
        raise NotFound("Decision not found in this Extensyv")
    return d
def record(s: Session, extensyv: Extensyv, actor_id: str, decision_id: str, real_option_id: str | None) -> dict[str, Any]:
    """What the real meeting decided: one of the decision's options, or None for none of them. Written once."""
    if not extensyv.shadow:
        raise Conflict("Only a shadow Extensyv compares itself with a real meeting")
    d = _decision(s, extensyv, decision_id)
    if actor_id not in (extensyv.owner_id, d.decider_id):
        raise AuthorityError(actor_id, "record_shadow_outcome", "only the owner or the decider can say what the real meeting decided")
    if real_option_id is not None and real_option_id not in {o.get("id") for o in d.options}:
        raise Invalid("real_option_id must be one of the decision's options, or empty when it chose none of them")
    if s.exec(select(ShadowComparison).where(ShadowComparison.decision_id == d.id)).first() is not None:
        raise Conflict("The real outcome is already recorded for this decision and cannot be changed")
    before = s.exec(select(Card.id).where(Card.decision_id == d.id)).first() is None
    row = ShadowComparison(org_id=extensyv.org_id, extensyv_id=extensyv.id, decision_id=d.id, real_option_id=real_option_id,
                           recorded_by=actor_id, recorded_before_card=before)
    s.add(row)
    try:
        s.commit()
    except IntegrityError:
        s.rollback()
        raise Conflict("The real outcome is already recorded for this decision and cannot be changed") from None
    try:
        ledger.record(extensyv.id, "shadow_outcome_recorded", actor_id,
                      {"decision_id": d.id, "real_option_id": real_option_id, "before_card": before})
    except Exception:
        s.delete(row)  # no row without its ledger event, so the person can try again
        s.commit()
        raise
    return compare_one(s, d, row)
def compare_one(s: Session, d: Decision, row: ShadowComparison | None) -> dict[str, Any]:
    """Card against the real outcome. `matched` is None when there is nothing to compare: no card yet, a split card (which
    recommends nothing) or no recorded outcome."""
    cards = s.exec(select(Card).where(Card.decision_id == d.id).order_by(Card.iteration.desc(), Card.shown_at.desc())).all()
    latest = next((c for c in cards if c.user_id == d.decider_id), cards[0] if cards else None)
    recommended = trust._recommended(s, d)  # noqa: SLF001 - the same reading the trust numbers use
    matched = None
    if row is not None and latest is not None and latest.card_type == "recommendation" and recommended:
        matched = row.real_option_id == recommended
    return {"decision_id": d.id, "title": d.title, "recorded": row is not None,
            "real_option_id": row.real_option_id if row else None,
            "recorded_before_card": row.recorded_before_card if row else None,
            "card_kind": latest.card_type if latest else None, "recommended_option_id": recommended if latest else None,
            "matched": matched}
def for_extensyv(s: Session, extensyv: Extensyv) -> dict[str, Any]:
    rows = {r.decision_id: r for r in s.exec(select(ShadowComparison).where(ShadowComparison.extensyv_id == extensyv.id)).all()}
    decisions = s.exec(select(Decision).where(Decision.extensyv_id == extensyv.id).order_by(Decision.created_at)).all()
    return {"shadow": bool(extensyv.shadow), "comparisons": [compare_one(s, d, rows.get(d.id)) for d in decisions] if extensyv.shadow else []}
