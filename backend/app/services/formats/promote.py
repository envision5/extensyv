"""Promote a format outcome to a decision: a brainstorm shortlist (its options become the decision's options) or a
status digest's "decision needed". The decision goes into the same Meenoe or a new decision-format Meenoe with
the same participants (their mandates copied), and runs the decision protocol."""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from sqlmodel import select

from ...db import session_scope
from ...models import Mandate, Meenoe
from ...orchestrator.authority import AuthorityError
from ...util import iso, utcnow
from .. import decisions, ledger, meenoes
from ..errors import Conflict, Invalid
from . import outcomes

if TYPE_CHECKING:  # pragma: no cover
    from ...runtime import Runtime


def _options(meenoe: Meenoe, payload: dict, option_ids: list[str], item_id: str | None) -> tuple[str, list[dict], dict]:
    if meenoe.format == "brainstorm":
        shortlist = payload.get("options", [])
        chosen = [o for o in shortlist if not option_ids or o["id"] in option_ids]
        unknown = set(option_ids) - {o["id"] for o in shortlist}
        if unknown:
            raise Invalid(f"Unknown shortlist option(s): {', '.join(sorted(unknown))}")
        if len(chosen) < 2:
            raise Invalid("A decision needs at least two options from the shortlist")
        opts = [{"id": o["id"], "label": o["label"],
                 "detail": o.get("detail", "") + (f" Risks: {'; '.join(o['risks'])}" if o.get("risks") else "")}
                for o in chosen]
        title = f"Choose: {payload.get('problem') or meenoe.title}"
        return title, opts, {"source": "shortlist", "option_ids": [o["id"] for o in chosen]}
    if meenoe.format == "status":
        item = next((d for d in payload.get("decisions_needed", []) if d.get("id") == item_id), None)
        if item is None:
            raise Invalid("item_id must name one of the digest's decisions_needed")
        labels = item.get("options") or ["Yes", "No"]
        opts = [{"id": f"opt-{n}", "label": str(lbl)[:200]} for n, lbl in enumerate(labels, 1)]
        return item["title"], opts, {"source": "decision_needed", "item_id": item_id}
    raise Invalid(f"A {meenoe.format} outcome cannot be promoted to a decision")


async def promote(rt: "Runtime", meenoe_id: str, actor_id: str, *, target: str = "new", option_ids: list[str] | None = None,
                  item_id: str | None = None, title: str | None = None, description: str = "",
                  decider_id: str | None = None, decision_type: str = "other") -> dict[str, Any]:
    with session_scope() as s:
        meenoe = decisions.get_meenoe(s, meenoe_id)
        if actor_id != meenoe.owner_id:
            raise AuthorityError(actor_id, "promote", "only the owner can promote an outcome to a decision")
        o = outcomes.require(s, meenoe_id)
        default_title, opts, source = _options(meenoe, o.payload, option_ids or [], item_id)
        participants = s.exec(select(Mandate).where(Mandate.meenoe_id == meenoe_id).order_by(Mandate.created_at)).all()
        copies = [(m.user_id, m.authority_level, m.preferences, m.rules, m.escalation_thresholds, m.configured)
                  for m in participants]
        org_id, owner_id, src_title, constraints_ = meenoe.org_id, meenoe.owner_id, meenoe.title, meenoe.constraints
        status = meenoe.status
    spec = {"title": (title or default_title)[:200], "description": description or f"Promoted from \"{src_title}\".",
            "decision_type": decision_type, "options": opts, "decider_id": decider_id or owner_id}
    if target == "same":
        if status not in ("running", "closed"):
            raise Conflict("Start the Meenoe before promoting its outcome")
        with session_scope() as s:
            meenoe = decisions.get_meenoe(s, meenoe_id)
            if meenoe.status == "closed":  # reopen: the promoted decision is deliberated here
                meenoe.status = "running"
                s.add(meenoe)
                s.commit()
                ledger.record(meenoe_id, "meenoe_reopened", actor_id, {"reason": "outcome promoted"})
            d = decisions.create_decision(s, meenoe, actor_id, **spec)
            decision_id, new_meenoe_id = d.id, meenoe_id
        await rt.orchestrator.start_decision(decision_id)
    else:
        with session_scope() as s:
            # Guests are invited to one Meenoe on purpose; they are not carried into a new one.
            from .. import guests
            skipped = [u for u, *_ in copies if guests.is_guest_user(s, org_id, u)]
            copies = [c for c in copies if c[0] not in skipped]
            new = meenoes.create_meenoe(
                s, org_id, owner_id, title=spec["title"], objective=f"Decide, following \"{src_title}\"",
                constraint_list=constraints_, start_time=utcnow(), duration_minutes=60,
                invitees=[{"user_id": u, "authority_level": lvl if lvl != "decider" else "consulted"}
                          for u, lvl, *_ in copies if u != owner_id],
                decision_specs=[spec], fmt="decision")
            new_meenoe_id = new.id
            for uid, _lvl, prefs, rules, thresholds, configured in copies:  # the same people, the same mandates
                m = meenoes.get_mandate_or_none(s, new_meenoe_id, uid)
                if m is not None:
                    m.preferences, m.rules, m.escalation_thresholds = dict(prefs or {}), list(rules or []), \
                        dict(thresholds or {})
                    m.configured = configured
                    s.add(m)
            s.commit()
            decision_id = s.exec(select(decisions.Decision.id).where(
                decisions.Decision.meenoe_id == new_meenoe_id)).first()
        await meenoes.start(rt, new_meenoe_id, actor_id)
    record = {"decision_id": decision_id, "meenoe_id": new_meenoe_id, "target": target, **source, "at": iso(utcnow())}
    if target != "same" and skipped:
        record["guests_not_carried"] = skipped
    promotions = outcomes.payload_of(meenoe_id).get("promotions", []) + [record]
    outcomes.update_payload(meenoe_id, actor_id, {"promotions": promotions}, "outcome_promoted")
    return record
