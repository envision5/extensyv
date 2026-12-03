"""Signature requests: who may sign, what a signature binds, and `verify` noticing tampering."""
from __future__ import annotations
from datetime import timedelta
import pytest
from sqlalchemy import text
from sqlmodel import select
from app.db import session_scope
from app.models import Signature, SignatureRequest
from app.services import signatures
from app.util import utcnow
from tests.conftest import h
from tests.helpers_followups import get, in_hours, ledger_events, post, room, set_status, tamper  # noqa: F401
BODY = "We, the undersigned, adopt the vendor security policy.\n\nSection 1. Passwords are kept in a manager."
def base(mid):
    return f"/api/extensyvs/{mid}/signatures"
def make(client, mid, **over):
    return post(client, "alice", base(mid), {"title": "Vendor security policy", "body": BODY,
                                              "signers": [{"user_id": "bob", "role": "Procurement"}, "carol"], **over}, 201).json()
def sign(client, mid, rid, user, name, body_hash, intent=True):
    return post(client, user, f"{base(mid)}/{rid}/sign", {"typed_name": name, "body_hash": body_hash, "intent": intent})
BOB, CAROL = "Bob Rivera", "Carol Okafor"
def test_everyone_signs_and_the_request_completes_with_evidence(client, room):
    r = make(client, room)
    assert r["status"] == "open" and len(r["body_hash"]) == 64 and r["signed"] == 0
    assert [s["state"] for s in r["signers"]] == ["pending", "pending"] and r["signers"][0]["role"] == "Procurement"
    assert get(client, "bob", f"{base(room)}/{r['id']}").json()["can_sign"] is True
    assert get(client, "alice", f"{base(room)}/{r['id']}").json()["can_sign"] is False  # the owner was not asked
    first = sign(client, room, r["id"], "bob", "bob   RIVERA", r["body_hash"]).json()  # case and spacing do not matter
    assert first["status"] == "open" and first["signed"] == 1 and first["my_state"] == "signed"
    assert first["signers"][0]["typed_name"] == "bob   RIVERA"
    done = sign(client, room, r["id"], "carol", CAROL, r["body_hash"]).json()
    assert done["status"] == "completed" and len(done["evidence_hash"]) == 64
    assert sign(client, room, r["id"], "carol", CAROL, r["body_hash"]).status_code == 409
    events = [e.event_type for e in ledger_events(room)]
    assert events.count("signature_signed") == 2 and "signature_request_completed" in events
    signed = ledger_events(room, "signature_signed")[0].payload
    assert signed["body_hash"] == r["body_hash"] and signed["seal"] and BOB not in str(signed)  # the name is sealed
    check = get(client, "alice", f"{base(room)}/{r['id']}/verify").json()
    assert check["ok"] is True and check["evidence_ok"] and len(check["signatures"]) == 2
    assert client.get(f"/api/extensyvs/{room}/ledger/verify", headers=h("alice")).json()["ok"] is True
def test_a_signature_needs_the_signers_own_name_intent_and_the_exact_text(client, room):
    r = make(client, room)
    assert sign(client, room, r["id"], "bob", "Carol Okafor", r["body_hash"]).status_code == 422  # not their name
    assert sign(client, room, r["id"], "bob", BOB, r["body_hash"], intent=False).status_code == 422
    assert sign(client, room, r["id"], "bob", BOB, "0" * 64).status_code == 422  # not the text on record
    assert sign(client, room, r["id"], "alice", "Alice Chen", r["body_hash"]).status_code == 403
    assert sign(client, room, r["id"], "dana", "Dana Ito", r["body_hash"]).status_code == 404  # not in this Extensyv
    assert get(client, "alice", f"{base(room)}/{r['id']}").json()["signed"] == 0
    assert ledger_events(room, "signature_signed") == []
def test_a_sequential_request_waits_for_the_signer_before(client, room):
    r = make(client, room, ordered=True)
    assert [s["state"] for s in r["signers"]] == ["pending", "queued"]
    early = sign(client, room, r["id"], "carol", CAROL, r["body_hash"])
    assert early.status_code == 409 and "Bob Rivera" in early.json()["detail"]
    sign(client, room, r["id"], "bob", BOB, r["body_hash"])
    assert sign(client, room, r["id"], "carol", CAROL, r["body_hash"]).json()["status"] == "completed"
def test_a_decline_stops_the_request_and_the_owner_is_told(client, room):
    r = make(client, room)
    out = post(client, "bob", f"{base(room)}/{r['id']}/decline", {"reason": "Section 1 is wrong"}, 200).json()
    assert out["status"] == "declined" and out["signers"][0]["state"] == "declined"
    assert sign(client, room, r["id"], "carol", CAROL, r["body_hash"]).status_code == 409
    decl = ledger_events(room, "signature_declined")[0]
    assert decl.actor_id == "bob" and "Section 1" not in str(decl.payload)  # the reason is sealed
    assert get(client, "alice", f"{base(room)}/{r['id']}/verify").json()["ok"] is True
def test_only_the_owner_requests_and_cancels(client, room):
    assert post(client, "bob", base(room), {"title": "x", "body": "y", "signers": ["carol"]}).status_code == 403
    r = make(client, room)
    assert post(client, "bob", f"{base(room)}/{r['id']}/cancel").status_code == 403
    assert post(client, "alice", f"{base(room)}/{r['id']}/cancel", None, 200).json()["status"] == "cancelled"
    assert sign(client, room, r["id"], "bob", BOB, r["body_hash"]).status_code == 409
def test_requests_are_validated(client, room):
    for bad in ({"signers": []}, {"signers": ["dana"]}, {"source": "memo"}, {"body": "  "}, {"due_at": "2001-01-01T00:00:00Z"}):
        body = {"title": "x", "body": BODY, "signers": ["bob"], **bad}
        assert post(client, "alice", base(room), body).status_code == 422, bad
def test_the_minutes_can_be_the_document(client, room):
    r = post(client, "alice", base(room), {"title": "Minutes", "source": "minutes", "signers": ["bob"]}, 201).json()
    assert "Q4 Vendor Consolidation" in r["body"] and "Ledger events" not in r["body"]  # no changing integrity line in a signed text
    assert sign(client, room, r["id"], "bob", BOB, r["body_hash"]).json()["status"] == "completed"
def test_a_request_expires_at_its_deadline(client, room):
    r = make(client, room, due_at=in_hours(1))
    with session_scope() as s:
        row = s.get(SignatureRequest, r["id"])
        row.due_at = row.created_at
        s.add(row)
        s.commit()
    assert sign(client, room, r["id"], "bob", BOB, r["body_hash"]).status_code == 409
    assert get(client, "alice", f"{base(room)}/{r['id']}").json()["status"] == "expired"
    s2 = make(client, room, due_at=in_hours(1), title="Second")
    # the deadline is an hour away, so only this call can close it: the scheduler sweeps every few hundred
    # milliseconds and would close a request that is already overdue before the test could count it
    assert signatures.expire_due(utcnow() + timedelta(hours=2)) == 1
    with session_scope() as s:
        assert s.get(SignatureRequest, s2["id"]).status == "expired"
# ----------------------------------------------------------------------------------------------- tamper evidence
def finished(client, room):
    r = make(client, room)
    sign(client, room, r["id"], "bob", BOB, r["body_hash"])
    sign(client, room, r["id"], "carol", CAROL, r["body_hash"])
    return r
def verify(client, room, rid):
    return get(client, "alice", f"{base(room)}/{rid}/verify").json()
def test_verify_notices_an_edited_document(client, room):
    r = finished(client, room)
    tamper("UPDATE signature_requests SET body = :b WHERE id = :i", {"b": BODY + " (and a clause)", "i": r["id"]})
    out = verify(client, room, r["id"])
    assert out["ok"] is False and out["reason"] == "body_changed" and out["body_ok"] is False
def test_verify_notices_an_edited_seal_or_name(client, room):
    r = finished(client, room)
    tamper("UPDATE signatures SET typed_name = 'Robert Rivera' WHERE user_id = 'bob'")
    out = verify(client, room, r["id"])
    assert out["ok"] is False and out["reason"] == "signature_mismatch"
    assert [c["seal_ok"] for c in out["signatures"]] == [False, True]
def test_verify_notices_a_removed_signature_and_a_forged_one(client, room):
    r = finished(client, room)
    with session_scope() as s:
        s.execute(text("DELETE FROM signatures WHERE user_id = 'carol'"))
        s.commit()
    gone = verify(client, room, r["id"])
    assert gone["ok"] is False and [c["row_present"] for c in gone["signatures"]] == [True, False]
    other = make(client, room, title="Other")
    with session_scope() as s:  # a row written outside the app: no seal can match, and the ledger has no event for it
        s.add(Signature(org_id="acme-org", extensyv_id=room, request_id=other["id"], user_id="bob", action="signed",
                        typed_name=BOB, body_hash=other["body_hash"], seal="forged"))
        s.commit()
    assert verify(client, room, other["id"])["ok"] is False
def test_a_signature_is_never_updated(client, room):
    finished(client, room)
    with session_scope() as s:
        sig = s.exec(select(Signature)).first()
        sig.typed_name = "changed"
        s.add(sig)
        with pytest.raises(RuntimeError, match="never changed"):
            s.commit()
def test_signing_is_not_something_software_can_do():
    import inspect
    assert list(inspect.signature(signatures.sign).parameters) == ["s", "request_id", "user_id", "typed_name", "body_hash", "intent"]
    from app.reserved import capabilities
    from app.flows import kinds
    assert capabilities.classes_of(kinds.capability_for("signature", {})) == ("sign_document",)
def test_the_summary_lists_documents_waiting_for_me(client, room):
    r = make(client, room)
    mine = get(client, "bob", "/api/me/followups").json()
    assert [x["id"] for x in mine["signatures"]] == [r["id"]] and mine["count"] == 1
    sign(client, room, r["id"], "bob", BOB, r["body_hash"])
    assert get(client, "bob", "/api/me/followups").json()["count"] == 0
    assert get(client, "carol", "/api/me/followups").json()["count"] == 1
