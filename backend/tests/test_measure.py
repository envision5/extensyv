"""Measurement: a shadow Extensyv is compared with the real outcome and never acted on; Insights by meeting type reports nothing as a
rate until there is evidence, and keeps shadow runs out of the real numbers."""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
import pytest
from sqlmodel import select
from app.db import session_scope
from app.demo_data import MANDATES, extensyv_payload
from app.measure import insights
from app.models import Decision, DecisionOutcome, Flow, LedgerEvent, Extensyv, Ping, PingDelivery, ShadowComparison
from app.services import decisions as decisions_svc
from app.services import ledger, privacy
from tests.conftest import h, lock_everyone_and_start, wait_card, wait_for
def make(client, user: str = "alice", shadow: bool = False, hours: int = 30) -> dict:
    body = {**extensyv_payload(datetime.now(timezone.utc) + timedelta(hours=hours)), "shadow": shadow}
    r = client.post("/api/extensyvs", json=body, headers=h(user))
    assert r.status_code == 201, r.text
    m = r.json()
    for uid, mandate in MANDATES.items():
        assert client.put(f"/api/extensyvs/{m['id']}/mandates/me", json=mandate, headers=h(uid)).status_code == 200
    decs = {d["title"]: d for d in client.get(f"/api/extensyvs/{m['id']}/decisions", headers=h(user)).json()}
    return {"id": m["id"], "extensyv": m, "decisions": decs}
def decide(client, extensyv: dict, title: str = "Logistics consolidation", option: int = 0) -> tuple[str, str]:
    """The decider answers the card. Returns (decision id, chosen option id)."""
    lock_everyone_and_start(client, extensyv["id"])
    d = extensyv["decisions"][title]
    card = wait_card(client, "alice", d["id"])
    choice = card["payload"]["options"][option]["option_id"]
    assert client.post(f"/api/cards/{card['id']}/respond", headers=h("alice"), json={"response": "approve", "option_id": choice}).status_code == 200
    wait_for(lambda: client.get(f"/api/decisions/{d['id']}", headers=h("alice")).json()["status"] == "decided")
    return d["id"], choice
def option_ids(client, decision_id: str) -> list[str]:
    return [o["id"] for o in client.get(f"/api/decisions/{decision_id}", headers=h("alice")).json()["options"]]
def count(model, **where) -> int:
    with session_scope() as s:
        q = select(model)
        for k, v in where.items():
            q = q.where(getattr(model, k) == v)
        return len(s.exec(q).all())
# ----------------------------------------------------------------------------------------------- shadow: never acted on
def test_the_shadow_flag_is_set_at_creation_and_written_to_the_ledger(client, demo):
    sh = make(client, shadow=True)
    assert sh["extensyv"]["shadow"] is True and demo["extensyv"]["shadow"] is False
    with session_scope() as s:
        ev = [e for e in ledger.list_events(s, sh["id"]) if e.event_type == "extensyv_created"][0]
        assert ev.payload["shadow"] is True
        assert "shadow" not in [e for e in ledger.list_events(s, demo["id"]) if e.event_type == "extensyv_created"][0].payload
    assert client.patch(f"/api/extensyvs/{sh['id']}", json={"shadow": False}, headers=h("alice")).status_code in (404, 405)  # no way to relabel
def test_a_shadow_decision_starts_no_follow_through_but_a_real_one_does(client, demo):
    decide(client, demo)
    wait_for(lambda: count(Flow, extensyv_id=demo["id"]) >= 1, what="a flow for the real Extensyv")
    sh = make(client, shadow=True)
    did, _ = decide(client, sh)
    wait_for(lambda: count(DecisionOutcome, decision_id=did) == 1, what="the outcome")
    assert count(Flow, extensyv_id=sh["id"]) == 0
def test_an_approved_outcome_of_a_shadow_extensyv_starts_nothing(client, demo, monkeypatch):
    from app import flows
    asked = []
    monkeypatch.setattr(flows.engine, "request_for_outcome", lambda mid: asked.append(mid))
    sh = make(client, shadow=True)
    flows._on_outcome_approved(sh["id"])
    flows._on_outcome_approved(demo["id"])
    assert asked == [demo["id"]]
def test_the_decision_made_webhook_is_not_sent_for_a_shadow_extensyv(client, demo, monkeypatch):
    from app.services import webhooks
    sent = []
    monkeypatch.setattr(webhooks, "emit", lambda org, event, *a, **k: sent.append((event, org)))
    sh = make(client, shadow=True)
    decisions_svc._emit(sh["id"], "decision_made", "t", "x", "/p")
    decisions_svc._emit(sh["id"], "decision_failed", "t", "x", "/p")
    decisions_svc._emit(sh["id"], "extensyv_started", "t", "x", "/p")
    decisions_svc._emit(demo["id"], "decision_made", "t", "x", "/p")
    assert [e for e, _ in sent] == ["extensyv_started", "decision_made"]
def test_a_shadow_run_returns_no_time_because_the_real_meeting_happened(client, demo):
    real_id, _ = decide(client, demo)
    sh = make(client, shadow=True)
    shadow_id, _ = decide(client, sh)
    wait_for(lambda: count(DecisionOutcome, decision_id=shadow_id) == 1 and count(DecisionOutcome, decision_id=real_id) == 1, what="both outcomes")
    with session_scope() as s:
        real = s.exec(select(DecisionOutcome).where(DecisionOutcome.decision_id == real_id)).one()
        shadowed = s.exec(select(DecisionOutcome).where(DecisionOutcome.decision_id == shadow_id)).one()
    assert real.minutes_returned > 0 and shadowed.minutes_replaced == 0 and shadowed.minutes_returned == 0
# ----------------------------------------------------------------------------------------------- recording the real outcome
def test_the_real_outcome_is_written_once_before_the_card_and_compared_with_it(client, people):
    sh = make(client, shadow=True)
    did = sh["decisions"]["Logistics consolidation"]["id"]
    opts = option_ids(client, did)
    url = f"/api/extensyvs/{sh['id']}/shadow/{did}"
    assert client.post(url, json={"real_option_id": "nonsense"}, headers=h("alice")).status_code == 422
    assert client.post(url, json={"real_option_id": opts[0]}, headers=h("bob")).status_code == 403  # a participant who is not the owner or decider
    r = client.post(url, json={"real_option_id": opts[0]}, headers=h("alice"))
    assert r.status_code == 201, r.text
    assert r.json()["recorded_before_card"] is True and r.json()["matched"] is None  # no card yet
    assert client.post(url, json={"real_option_id": opts[1]}, headers=h("alice")).status_code == 409  # never changed
    with session_scope() as s:
        ev = [e for e in ledger.list_events(s, sh["id"]) if e.event_type == "shadow_outcome_recorded"]
        assert len(ev) == 1 and ev[0].payload == {"decision_id": did, "real_option_id": opts[0], "before_card": True}
        assert ledger.verify(s, sh["id"])["ok"]
    decide(client, sh)
    view = client.get(f"/api/extensyvs/{sh['id']}/shadow", headers=h("bob")).json()
    one = next(c for c in view["comparisons"] if c["decision_id"] == did)
    assert view["shadow"] and one["recorded"] and one["card_kind"] in ("recommendation", "disagreement")
    if one["card_kind"] == "recommendation":
        assert one["matched"] == (one["recommended_option_id"] == opts[0])
    else:
        assert one["matched"] is None  # a split card recommends nothing, so there is nothing to match
def test_a_real_meeting_decided_none_of_the_options_and_a_late_record_says_so(client, people):
    sh = make(client, shadow=True)
    decide(client, sh)
    did = sh["decisions"]["Acme renewal"]["id"]
    wait_card(client, "alice", did)
    r = client.post(f"/api/extensyvs/{sh['id']}/shadow/{did}", json={"real_option_id": None}, headers=h("alice"))
    assert r.status_code == 201 and r.json()["real_option_id"] is None and r.json()["recorded_before_card"] is False
    if r.json()["card_kind"] == "recommendation":
        assert r.json()["matched"] is False
def test_only_a_shadow_extensyv_takes_a_real_outcome(client, demo):
    did = demo["decisions"]["Logistics consolidation"]["id"]
    r = client.post(f"/api/extensyvs/{demo['id']}/shadow/{did}", json={"real_option_id": None}, headers=h("alice"))
    assert r.status_code == 409
    assert client.get(f"/api/extensyvs/{demo['id']}/shadow", headers=h("alice")).json() == {"shadow": False, "comparisons": []}
def test_a_shadow_extensyv_does_not_repeat(client, people):
    sh = make(client, shadow=True)
    rule = {"freq": "daily", "time": "09:00", "tz": "UTC"}
    r = client.post("/api/setup/series", json={"extensyv_id": sh["id"], "rule": rule}, headers=h("alice"))
    assert r.status_code == 422 and "does not repeat" in r.text


def test_purging_a_shadow_extensyv_removes_its_comparisons(client, people):
    sh = make(client, shadow=True)
    did = sh["decisions"]["Logistics consolidation"]["id"]
    client.post(f"/api/extensyvs/{sh['id']}/shadow/{did}", json={"real_option_id": option_ids(client, did)[0]}, headers=h("alice"))
    assert count(ShadowComparison, extensyv_id=sh["id"]) == 1
    privacy.purge_extensyv(sh["id"], "test")
    assert count(ShadowComparison, extensyv_id=sh["id"]) == 0 and count(Extensyv, id=sh["id"]) == 0
# ----------------------------------------------------------------------------------------------- insights by type
def types(client, user: str = "alice") -> dict:
    r = client.get("/api/insights/types", headers=h(user))
    assert r.status_code == 200, r.text
    return {t["format"]: t for t in r.json()["types"]}
def need(monkeypatch, evidence: int, pings: int = 3) -> None:
    from app.services import app_settings
    original = app_settings.for_org
    chosen = {"insights_min_evidence": evidence, "insights_min_pings": pings}
    monkeypatch.setattr(app_settings, "for_org", lambda org, key: chosen[key] if key in chosen else original(org, key))
def test_a_type_without_enough_closed_decisions_is_not_yet_measured(client, demo):
    decide(client, demo)
    wait_for(lambda: count(DecisionOutcome) == 1)
    row = types(client)["decision"]
    assert row["closed"] == 1 and row["needed"] == 5 and row["measured"] is False
    assert not {"agreement_rate", "minutes_returned", "flows", "ping_response"} & set(row)  # counts only
def test_a_measured_type_reports_agreement_time_and_flows_and_leaves_shadow_runs_out(client, demo, monkeypatch):
    need(monkeypatch, 1)
    decide(client, demo)
    sh = make(client, shadow=True)
    decide(client, sh)
    wait_for(lambda: count(DecisionOutcome) == 2, what="both outcomes")
    row = types(client)["decision"]
    assert row["measured"] and row["closed"] == 1 and row["extensyvs"] == 1  # the shadow Extensyv is not counted as real
    assert (row["agreement_rate"] is None) == (not row["recommendation_share"])  # a split card recommends nothing to agree with
    assert row["agreement_rate"] in (None, 0.0, 1.0) and row["minutes_returned"] > 0
    assert set(row["flows"]) == {"started", "done", "completion_rate"}
    assert row["shadow"]["extensyvs"] == 1 and row["shadow"]["compared"] == 0 and row["shadow"]["measured"] is False
def test_shadow_agreement_needs_its_own_evidence(client, people, monkeypatch):
    need(monkeypatch, 1)
    sh = make(client, shadow=True)
    did, chosen = decide(client, sh)
    wait_for(lambda: count(DecisionOutcome, decision_id=did) == 1)
    client.post(f"/api/extensyvs/{sh['id']}/shadow/{did}", json={"real_option_id": chosen}, headers=h("alice"))
    s = types(client)["decision"]["shadow"]
    assert s["measured"] and s["compared"] == 1 and s["before_card_share"] == 0.0  # written after the card, and the row says so
    assert "agreement_rate" in s
def test_ping_response_is_by_channel_and_waits_for_enough_answers(client, demo, monkeypatch):
    need(monkeypatch, 0, pings=3)
    t0 = datetime.now(timezone.utc) - timedelta(hours=3)
    with session_scope() as s:
        for i, mins in enumerate([5, 10, 20]):
            p = Ping(org_id=demo["extensyv"].get("org_id") or "acme-org", user_id="bob", kind="card", ref_type="card", ref_id=f"c{i}",
                     extensyv_id=demo["id"], status="answered", created_at=t0, answered_at=t0 + timedelta(minutes=mins + 1))
            s.add(p)
            s.flush()
            s.add(PingDelivery(org_id=p.org_id, ping_id=p.id, user_id="bob", channel_kind="whatsapp", status="delivered",
                               sent_at=t0 + timedelta(minutes=1)))
        for i, mins in enumerate([2, 4]):  # two answered in the app: too few to report
            s.add(Ping(org_id="acme-org", user_id="carol", kind="card", ref_type="card", ref_id=f"a{i}", extensyv_id=demo["id"],
                       status="answered", created_at=t0, answered_at=t0 + timedelta(minutes=mins)))
        s.commit()
    rows = {r["channel"]: r for r in types(client)["decision"]["ping_response"]}
    assert rows["whatsapp"]["answered"] == 3 and rows["whatsapp"]["median_minutes"] == 10.0  # counted from the message, not from creation
    assert rows["app"]["answered"] == 2 and rows["app"]["median_minutes"] is None
def test_only_admins_and_auditors_read_insights(client, demo):
    assert client.get("/api/insights/types", headers=h("bob")).status_code == 403
    assert client.get("/api/insights/types", headers=h("dana")).status_code == 200
