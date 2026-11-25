"""Chain heads: removing the newest events of a ledger or audit chain is detected (spec: ledger-head-anchoring)."""
from __future__ import annotations

import base64
import hashlib
import uuid
from datetime import timedelta

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import delete, update
from sqlmodel import select

from app import crypto
from app.db import session_scope
from app.models import ChainHead, LedgerEvent, Meenoe
from app.services import audit, chain, ledger
from app.util import utcnow
from tests.conftest import h


def _verify(mid: str) -> dict:
    with session_scope() as s:
        return ledger.verify(s, mid)


def _drop_newest(mid: str, n: int) -> None:
    """Raw bulk delete: bypasses the ORM guard exactly as an attacker with database access would."""
    with session_scope() as s:
        ids = [e.id for e in s.exec(select(LedgerEvent).where(LedgerEvent.meenoe_id == mid)
                                    .order_by(LedgerEvent.seq.desc()).limit(n)).all()]
        s.execute(delete(LedgerEvent).where(LedgerEvent.id.in_(ids)))
        s.commit()


def test_intact_chain_is_anchored(client, demo):
    v = _verify(demo["id"])
    assert v["ok"] and v["anchored"] and v["reason"] is None
    assert v["length"] == v["events"] > 0 and v["head"]


def test_deleting_the_newest_events_is_detected(client, demo):
    before = _verify(demo["id"])
    _drop_newest(demo["id"], 1)
    v = _verify(demo["id"])
    assert not v["ok"] and v["reason"] == "truncated"
    assert v["length"] == before["length"] - 1
    # the same answer through the API an auditor uses
    api = client.get(f"/api/meenoes/{demo['id']}/ledger/verify", headers=h("dana")).json()
    assert api["ok"] is False and api["reason"] == "truncated"


def test_rewriting_the_head_without_the_key_is_detected(client, demo):
    mid = demo["id"]
    _drop_newest(mid, 2)
    with session_scope() as s:  # an attacker also rewinds the recorded head to match the shorter chain
        tail = s.exec(select(LedgerEvent).where(LedgerEvent.meenoe_id == mid)
                      .order_by(LedgerEvent.seq.desc()).limit(1)).one()
        n = len(ledger.list_events(s, mid))
        s.execute(update(ChainHead).where(ChainHead.chain_key == f"ledger:{mid}")
                  .values(length=n, head_hash=tail.hash))
        s.commit()
    v = _verify(mid)
    assert not v["ok"] and v["reason"] == "anchor_invalid"


def test_rows_added_outside_the_application_are_detected(client, demo):
    mid = demo["id"]
    with session_scope() as s:
        last = s.exec(select(LedgerEvent).where(LedgerEvent.meenoe_id == mid)
                      .order_by(LedgerEvent.seq.desc()).limit(1)).one()
        forged = LedgerEvent(seq=last.seq + 1000, org_id=last.org_id, meenoe_id=mid, event_type="decision_made",
                             actor_id="mallory", payload={}, prev_hash=last.hash)
        forged.hash = ledger._digest(last.hash, forged)  # a valid link: the event chain itself has no secret
        s.add(forged)
        s.commit()
    v = _verify(mid)
    assert not v["ok"] and v["reason"] == "head_mismatch"


def test_editing_an_event_is_still_reported_as_edited(client, demo):
    mid = demo["id"]
    with session_scope() as s:
        first = s.exec(select(LedgerEvent).where(LedgerEvent.meenoe_id == mid).order_by(LedgerEvent.seq)).first()
        s.execute(update(LedgerEvent).where(LedgerEvent.id == first.id).values(actor_id="mallory"))
        s.commit()
    v = _verify(mid)
    assert not v["ok"] and v["reason"] == "edited" and v["broken_at"] == first.id


def _drop_head(mid: str) -> None:
    with session_scope() as s:
        s.execute(delete(ChainHead).where(ChainHead.chain_key == f"ledger:{mid}"))
        s.commit()


def test_removing_the_head_together_with_the_newest_events_is_detected(client, demo):
    """The downgrade attack: delete the anchor too, hoping the chain is treated as one from before anchors."""
    mid = demo["id"]
    _drop_newest(mid, 2)
    _drop_head(mid)
    v = _verify(mid)
    assert not v["ok"] and v["reason"] == "unanchored" and v["anchored"] is False
    assert client.get(f"/api/meenoes/{mid}/ledger/verify", headers=h("dana")).json()["reason"] == "unanchored"


def test_an_append_cannot_re_anchor_a_chain_whose_head_was_removed(client, demo):
    mid = demo["id"]
    _drop_newest(mid, 1)
    _drop_head(mid)
    with pytest.raises(chain.ChainUnanchored):
        ledger.record(mid, "note_added", "alice", {"text": "blessing the shortened chain"})
    with session_scope() as s:
        assert s.get(ChainHead, f"ledger:{mid}") is None  # nothing was written
    assert _verify(mid)["reason"] == "unanchored"


def test_anchoring_a_chain_that_predates_heads_is_explicit_and_then_appends_work(client, demo):
    mid = demo["id"]
    _drop_head(mid)  # stands in for a chain written before heads existed
    assert not _verify(mid)["ok"]
    with session_scope() as s:
        assert chain.anchor_missing_heads(s) >= 1
        assert chain.anchor_missing_heads(s) == 0  # idempotent
    v = _verify(mid)
    assert v["ok"] and v["anchored"]
    ledger.record(mid, "note_added", "alice", {"text": "after anchoring"})
    assert _verify(mid)["length"] == v["length"] + 1


def test_an_empty_chain_is_valid_without_a_head(client, people):
    with session_scope() as s:
        v = ledger.verify(s, f"empty-{uuid.uuid4().hex}")
    assert v["ok"] and v["length"] == 0 and v["reason"] is None


def test_init_db_anchors_old_development_databases(client, demo):
    """Development databases are built without migrations, so init_db does what migration 0004 does."""
    from app import db
    mid = demo["id"]
    _drop_head(mid)
    db.init_db()
    assert _verify(mid)["ok"]


def test_the_audit_log_detects_truncation_too(client, people):
    org = people["org_id"]
    for i in range(3):
        audit.record(org, "setting_changed", "alice", payload={"i": i})
    with session_scope() as s:
        assert audit.verify(s, org)["ok"]
    with session_scope() as s:
        newest = s.exec(select(audit.AuditEvent).where(audit.AuditEvent.org_id == org)
                        .order_by(audit.AuditEvent.seq.desc())).first()
        s.execute(delete(audit.AuditEvent).where(audit.AuditEvent.id == newest.id))
        s.commit()
    with session_scope() as s:
        v = audit.verify(s, org)
    assert not v["ok"] and v["reason"] == "truncated"
    assert client.get("/api/org/audit/verify", headers=h("dana")).json()["reason"] == "truncated"


# ----------------------------------------------------------------------------------------------- keyring MAC
def _key(seed: bytes) -> str:
    return base64.b64encode(hashlib.sha256(seed).digest()).decode()


def test_mac_survives_key_rotation_and_rejects_tampering():
    old = crypto.Keyring(f"k1:{_key(b'one')}")
    token = old.mac("ledger:m|3|abc")
    rotated = crypto.Keyring(f"k2:{_key(b'two')},k1:{_key(b'one')}")
    assert rotated.check_mac("ledger:m|3|abc", token)
    assert not rotated.check_mac("ledger:m|2|abc", token)
    assert not rotated.check_mac("ledger:m|3|abc", "k3.deadbeef")
    assert not crypto.Keyring(f"k1:{_key(b'other')}").check_mac("ledger:m|3|abc", token)
    assert rotated.mac("x").startswith("k2.")


# ----------------------------------------------------------------------------------------------- property
@settings(max_examples=40, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(length=st.integers(min_value=1, max_value=25), also_drop_head=st.booleans(), data=st.data())
def test_removing_any_number_of_newest_events_is_always_detected(client, length, also_drop_head, data):
    """Whatever the attacker removes from the tail, with or without the head record, verify fails. Removing every
    event leaves an empty chain, which is only detectable while the head record exists."""
    mid = f"pbt-{uuid.uuid4().hex}"
    for i in range(length):
        ledger.record(mid, "note_added", "alice", {"i": i})
    assert _verify(mid)["ok"]
    k = data.draw(st.integers(min_value=1, max_value=length))
    _drop_newest(mid, k)
    if also_drop_head:
        _drop_head(mid)
    v = _verify(mid)
    if also_drop_head and k == length:
        assert v["ok"] and v["length"] == 0  # nothing left to verify: indistinguishable from a chain never written
    else:
        assert not v["ok"]
        assert v["reason"] == ("unanchored" if also_drop_head else "truncated")


# ----------------------------------------------------------------------------------------------- whole-chain removal
def _age_meenoe(mid: str) -> None:
    """Make a Meenoe older than the registry grace period (the grace covers a Meenoe committed a moment ago)."""
    with session_scope() as s:
        s.execute(update(Meenoe).where(Meenoe.id == mid).values(created_at=utcnow() - timedelta(hours=1)))
        s.commit()


def _wipe_ledger(mid: str) -> None:
    with session_scope() as s:
        s.execute(delete(LedgerEvent).where(LedgerEvent.meenoe_id == mid))
        s.execute(delete(ChainHead).where(ChainHead.chain_key == f"ledger:{mid}"))
        s.commit()


def _audit_verify(org: str) -> dict:
    with session_scope() as s:
        return audit.verify(s, org)


def test_deleting_a_whole_ledger_chain_with_its_head_is_detected(client, demo):
    mid = demo["id"]
    _age_meenoe(mid)
    _wipe_ledger(mid)
    v = _verify(mid)
    assert not v["ok"] and v["reason"] == "missing" and v["length"] == 0


def test_a_brand_new_meenoe_without_events_yet_is_not_flagged(client, people):
    """The Meenoe row is committed a moment before its first events; the grace period covers that window."""
    from app.models import Meenoe as M
    with session_scope() as s:
        m = M(title="t", objective="o", org_id=people["org_id"], owner_id="alice", start_time=utcnow())
        s.add(m)
        s.commit()
        mid = m.id
    assert _verify(mid)["ok"]


def test_deleting_a_meenoe_and_its_chain_is_caught_by_the_audit_log(client, demo, people):
    org, mid = people["org_id"], demo["id"]
    assert _audit_verify(org)["ok"]
    _wipe_ledger(mid)
    with session_scope() as s:  # an attacker removes the Meenoe's rows as well, and leaves the audit log alone
        s.execute(delete(Meenoe).where(Meenoe.id == mid))
        s.commit()
    v = _audit_verify(org)
    assert not v["ok"] and v["reason"] == "meenoe_removed" and v["missing_meenoes"] == [mid]
    assert client.get("/api/org/audit/verify", headers=h("dana")).json()["missing_meenoes"] == [mid]


def test_a_legitimate_purge_still_verifies(client, demo, people):
    from app.services import privacy
    org, mid = people["org_id"], demo["id"]
    privacy.purge_meenoe(mid, "retention", actor_id="alice")
    v = _audit_verify(org)
    assert v["ok"] and v["missing_meenoes"] == []


def test_wiping_the_audit_chain_is_caught_by_the_meenoes_that_remain(client, demo, people):
    org, mid = people["org_id"], demo["id"]
    _age_meenoe(mid)
    with session_scope() as s:
        s.execute(delete(audit.AuditEvent).where(audit.AuditEvent.org_id == org))
        s.execute(delete(ChainHead).where(ChainHead.chain_key == f"audit:{org}"))
        s.commit()
    v = _audit_verify(org)
    assert not v["ok"] and v["reason"] == "unregistered" and v["unregistered_meenoes"] == [mid]


def test_registering_meenoes_that_predate_the_registry_is_explicit_and_idempotent(client, demo, people):
    org, mid = people["org_id"], demo["id"]
    _age_meenoe(mid)
    with session_scope() as s:  # stands in for a database from before the registry existed
        s.execute(delete(audit.AuditEvent).where(audit.AuditEvent.event_type == "meenoe_created"))
        s.execute(delete(ChainHead).where(ChainHead.chain_key == f"audit:{org}"))
        s.commit()
    assert not _audit_verify(org)["ok"]
    with session_scope() as s:
        chain.anchor_missing_heads(s)
    assert audit.register_missing_meenoes() >= 1
    assert audit.register_missing_meenoes() == 0
    assert _audit_verify(org)["ok"]

def test_a_purge_never_looks_like_a_removal_while_it_is_in_progress(client, demo, people, monkeypatch):
    """The audit event is written before the rows go, so verifying at any moment of a purge is clean."""
    from app.services import privacy
    org, mid = people["org_id"], demo["id"]
    seen = {}
    real_delete = privacy.delete

    def spying_delete(table):
        seen.setdefault("audit_at_first_delete", _audit_verify(org))  # runs after the audit event, before any row goes
        return real_delete(table)

    monkeypatch.setattr(privacy, "delete", spying_delete)
    privacy.purge_meenoe(mid, "retention", actor_id="alice")
    assert seen["audit_at_first_delete"]["ok"]
    assert _audit_verify(org)["ok"]


def test_a_failed_purge_is_recorded_and_excuses_no_later_removal(client, demo, people, monkeypatch):
    from app.services import privacy
    org, mid = people["org_id"], demo["id"]

    def broken_delete(table):
        raise RuntimeError("disk full")

    monkeypatch.setattr(privacy, "delete", broken_delete)
    with pytest.raises(RuntimeError):
        privacy.purge_meenoe(mid, "retention", actor_id="alice")
    monkeypatch.undo()
    with session_scope() as s:
        kinds = [e.event_type for e in audit.list_events(s, org) if e.target_id == mid]
    assert "meenoe_purged" in kinds and "meenoe_purge_failed" in kinds
    assert _verify(mid)["ok"] and _audit_verify(org)["ok"]  # the Meenoe is still there, intact
    _wipe_ledger(mid)  # now someone removes it for real, pointing at the failed purge as cover
    with session_scope() as s:
        s.execute(delete(Meenoe).where(Meenoe.id == mid))
        s.commit()
    v = _audit_verify(org)
    assert not v["ok"] and v["reason"] == "meenoe_removed"