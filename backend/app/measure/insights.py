"""Insights by meeting type. Nothing is shown as a rate until the type has enough evidence: `closed` decisions (for the formats
that decide) or closed Extensyvs (for the others), or `compared` decisions for shadow runs. Below that the row says how many there
are and how many are needed. A shadow Extensyv never counts as evidence for the real thing, and never as time returned."""
from __future__ import annotations
from collections import defaultdict
from statistics import median
from typing import Any
from sqlmodel import Session, select
from ..services import app_settings
from ..models import DecisionOutcome, Flow, Extensyv, Ping, PingDelivery, ShadowComparison
from ..util import to_utc
DELIVERED = ("sent", "delivered", "seen")
def _rate(part: int, whole: int) -> float | None:
    return round(part / whole, 3) if whole else None
DECIDING = ("decision", "governance", "incident")  # the formats whose evidence is closed decisions
def _ping_rows(s: Session, org_id: str, extensyv_format: dict[str, str]) -> dict[str, dict[str, list[float]]]:
    """Minutes from the first message that reached the person to their answer, by meeting type and channel. A ping that never
    went out on a channel (the person saw it in the app) counts from when it was created, on the channel "app"."""
    pings = [p for p in s.exec(select(Ping).where(Ping.org_id == org_id, Ping.status == "answered")).all()
             if p.extensyv_id in extensyv_format and p.answered_at]
    sent: dict[str, list[PingDelivery]] = defaultdict(list)
    ids = [p.id for p in pings]
    if ids:
        for d in s.exec(select(PingDelivery).where(PingDelivery.org_id == org_id, PingDelivery.ping_id.in_(ids))).all():
            if d.status in DELIVERED and d.sent_at:
                sent[d.ping_id].append(d)
    out: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for p in pings:
        first = min(sent.get(p.id, []), key=lambda d: to_utc(d.sent_at), default=None)
        start, channel = (to_utc(first.sent_at), first.channel_kind) if first else (to_utc(p.created_at), "app")
        minutes = (to_utc(p.answered_at) - start).total_seconds() / 60
        if minutes >= 0:
            out[extensyv_format[p.extensyv_id]][channel].append(minutes)
    return out
def _mandate_basis(s: Session, decision_ids: list[str]) -> dict[str, Any]:
    """Of these decisions, how many were decided on a card whose agents all argued from a written mandate. Cards made before the
    basis was recorded are counted apart, never as written or as not written. If this share stays low, the basis line on the card
    is a label and the mandate step is not working."""
    from ..models import Card
    last: dict[str, Card] = {}
    if decision_ids:
        for c in s.exec(select(Card).where(Card.decision_id.in_(decision_ids)).order_by(Card.shown_at)).all():
            last[c.decision_id] = c  # the newest card is the one the decision rested on
    known = [c.payload["basis"] for c in last.values() if isinstance(c.payload, dict) and c.payload.get("basis")]
    full = sum(1 for b in known if b.get("all_written"))
    return {"decisions": len(decision_ids), "recorded": len(known), "all_written": full, "share": _rate(full, len(known))}
def _live_events(s: Session, org_id: str, extensyv_ids: set[str]) -> list[tuple[str, bool]]:
    """(Extensyv id, asked by a person) for every request for a live conversation. The agents' request is recorded with the
    actor "system"; a person's with their own id. The two are never added together: one moves when the agents improve, the
    other when people lose patience."""
    from ..models import LedgerEvent
    if not extensyv_ids:
        return []
    rows = s.exec(select(LedgerEvent.extensyv_id, LedgerEvent.actor_id).where(
        LedgerEvent.org_id == org_id, LedgerEvent.event_type == "live_meeting_requested",
        LedgerEvent.extensyv_id.in_(extensyv_ids))).all()
    return [(m, a != "system") for m, a in rows]
def _live_requests(events: list[tuple[str, bool]], extensyv_ids: set[str]) -> dict[str, int]:
    """On how many of these Extensyvs agents recommended a live conversation, and on how many a person asked for one. This counts
    only people who told Extensyv: a low figure does not mean no meeting was held elsewhere."""
    return {"extensyvs": len(extensyv_ids),
            "by_agents": len({m for m, person in events if m in extensyv_ids and not person}),
            "by_people": len({m for m, person in events if m in extensyv_ids and person})}
def by_type(s: Session, org_id: str) -> dict[str, Any]:
    need = app_settings.for_org(org_id, "insights_min_evidence")
    need_pings = app_settings.for_org(org_id, "insights_min_pings")
    extensyvs = list(s.exec(select(Extensyv).where(Extensyv.org_id == org_id)).all())
    real = {m.id: m for m in extensyvs if not m.shadow}
    shadow = {m.id: m for m in extensyvs if m.shadow}
    outcomes = [o for o in s.exec(select(DecisionOutcome).where(DecisionOutcome.org_id == org_id)).all() if o.extensyv_id in real]
    flows = [f for f in s.exec(select(Flow).where(Flow.org_id == org_id)).all() if f.extensyv_id in real and f.status != "proposing"]
    shadow_rows = [r for r in s.exec(select(ShadowComparison).where(ShadowComparison.org_id == org_id)).all() if r.extensyv_id in shadow]
    pings = _ping_rows(s, org_id, {m.id: m.format for m in real.values()})
    live_events = _live_events(s, org_id, set(real))
    from ..measure import shadow as shadow_mod
    from ..models import Decision
    types = []
    for fmt in sorted({m.format for m in extensyvs}):
        mine = [m for m in real.values() if m.format == fmt]
        outs = [o for o in outcomes if real[o.extensyv_id].format == fmt]
        closed = len(outs) if fmt in DECIDING else sum(1 for m in mine if m.status == "closed")
        row: dict[str, Any] = {"format": fmt, "extensyvs": len(mine), "closed": closed, "needed": need, "measured": closed >= need}
        if row["measured"]:
            decided = [o for o in outs if o.outcome == "decided"]
            with_rec = [o for o in decided if o.recommended_option_id]
            started = [f for f in flows if real[f.extensyv_id].format == fmt and f.status not in ("proposed", "rejected")]
            row.update({
                "decided": len(decided),
                "agreement_rate": _rate(sum(1 for o in with_rec if o.matched_recommendation), len(with_rec)),
                "recommendation_share": _rate(len(with_rec), len(decided)),  # the rest ended in a split card
                "mandates": _mandate_basis(s, [o.decision_id for o in decided]),
                "live": _live_requests(live_events, {m.id for m in mine}),
                "minutes_returned": round(sum(o.minutes_returned for o in outs), 2),
                "flows": {"started": len(started), "done": sum(1 for f in started if f.status == "done"),
                          "completion_rate": _rate(sum(1 for f in started if f.status == "done"), len(started))},
                "ping_response": [{"channel": ch, "answered": len(v), "median_minutes": round(median(v), 1) if len(v) >= need_pings else None}
                                  for ch, v in sorted(pings.get(fmt, {}).items())],
            })
        mine_shadow = {m.id for m in shadow.values() if m.format == fmt}
        compared = []
        if mine_shadow:
            decisions = {d.id: d for d in s.exec(select(Decision).where(Decision.extensyv_id.in_(mine_shadow))).all()}
            for r in shadow_rows:
                if r.extensyv_id in mine_shadow and r.decision_id in decisions:
                    compared.append((r, shadow_mod.compare_one(s, decisions[r.decision_id], r)))
        scored = [c for _, c in compared if c["matched"] is not None]
        row["shadow"] = {"extensyvs": len(mine_shadow), "compared": len(compared), "needed": need, "measured": len(compared) >= need,
                         **({"scored": len(scored), "agreement_rate": _rate(sum(1 for c in scored if c["matched"]), len(scored)),
                             "before_card_share": _rate(sum(1 for r, _ in compared if r.recorded_before_card), len(compared))}
                            if len(compared) >= need else {})}
        types.append(row)
    return {"min_evidence": need, "types": types}
