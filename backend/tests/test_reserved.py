"""Reserved actions (the "never without me" lists): the registry, the capability declarations, the gate, the API."""
from __future__ import annotations
import ast
import asyncio
import json
from pathlib import Path
import pytest
from sqlmodel import select
from app import crypto
from app.db import session_scope
from app.models import ReservedEntry
from app.reserved import capabilities, gate, registry, service
from app.reserved.errors import UndeclaredCapability
from tests.conftest import h
APP = Path(__file__).resolve().parents[1] / "app"
LOCALES = Path(__file__).resolve().parents[2] / "frontend" / "src" / "locales"
FLOOR = {"decide", "vote", "change_mandate", "lock_or_unlock_mandate"}
# capabilities used only by these tests
capabilities.register("test.send_message", ["send_external_message"])
capabilities.register("test.pay", ["authorize_payment"])
capabilities.register("test.sign_and_send", ["sign_document", "send_external_message"])
capabilities.register("test.close_decision", ["decide"])
capabilities.register_readonly("test.read_mandate")
def run(capability: str, org_id: str, users: list[str], context: str = "", llm=None) -> gate.GateResult:
    return asyncio.run(gate.check(capability, org_id=org_id, user_ids=users, context=context, llm=llm))
# ----------------------------------------------------------------------------------------------- the registry
def test_floor_is_exactly_the_four_classes_that_protect_the_promise():
    assert set(registry.FLOOR) == FLOOR
    for cid in FLOOR:
        assert registry.REGISTRY[cid].modes == ()  # software has no way to satisfy these by approval
def test_every_other_class_can_be_done_by_a_person():
    for c in registry.REGISTRY.values():
        assert c.description and c.label
        if not c.floor:
            assert registry.HUMAN_DOES in c.modes
def test_payments_and_signatures_are_never_authorized_into_software():
    for cid in ("authorize_payment", "sign_document", "approve_spend", "personnel_action"):
        assert registry.REGISTRY[cid].modes == (registry.HUMAN_DOES,)
def test_a_hold_that_covers_several_classes_allows_only_modes_every_class_allows():
    assert registry.allowed_modes(["send_external_message", "commit_contract_terms"]) == (
        registry.HUMAN_DOES, registry.HUMAN_AUTHORIZES)
    assert registry.allowed_modes(["send_external_message", "sign_document"]) == (registry.HUMAN_DOES,)
def test_every_class_has_text_in_english_and_spanish():
    for lang in ("en", "es"):
        data = json.loads((LOCALES / lang / "reserved.json").read_text(encoding="utf-8"))
        for cid in registry.REGISTRY:
            assert data["classes"][cid]["label"].strip(), (lang, cid)
            assert data["classes"][cid]["description"].strip(), (lang, cid)
# ----------------------------------------------------------------------------------------------- declarations
def test_a_capability_must_declare_classes_or_say_it_only_reads():
    with pytest.raises(ValueError):
        capabilities.register("test.empty", [])
    with pytest.raises(ValueError):
        capabilities.register("test.bad_class", ["pay_the_vendor"])
    with pytest.raises(UndeclaredCapability):
        capabilities.classes_of("test.never_declared")
    assert capabilities.classes_of("test.read_mandate") == ()
def test_a_capability_cannot_be_redeclared_with_other_classes():
    with pytest.raises(ValueError):
        capabilities.register("test.pay", ["sign_document"])
    capabilities.register("test.pay", ["authorize_payment"])  # the same declaration again is harmless
def test_the_gate_refuses_an_undeclared_capability(client, people):
    with pytest.raises(UndeclaredCapability):
        run("test.never_declared", people["org_id"], ["alice"])
# ----------------------------------------------------------------------------------------------- the gate
def test_read_only_capabilities_pass(client, people):
    assert run("test.read_mandate", people["org_id"], ["alice"]).status == gate.ALLOWED
def test_floor_classes_are_denied_not_held(client, people):
    r = run("test.close_decision", people["org_id"], ["alice"], "Pick the cheapest option")
    assert r.status == gate.DENIED and r.matches[0].source == "floor" and r.modes == ()
def test_shipped_classes_hold_by_default(client, people):
    r = run("test.send_message", people["org_id"], ["alice", "bob"], "Tell the vendor we accept")
    assert r.status == gate.HELD
    assert {m.source for m in r.matches} == {"org"} and r.modes == (registry.HUMAN_DOES, registry.HUMAN_AUTHORIZES)
    pay = run("test.pay", people["org_id"], ["alice"], "Pay invoice 17")
    assert pay.status == gate.HELD and pay.modes == (registry.HUMAN_DOES,)
def test_a_hold_with_two_classes_uses_the_narrower_modes(client, people):
    assert run("test.sign_and_send", people["org_id"], ["alice"], "x").modes == (registry.HUMAN_DOES,)
def test_admin_relaxes_a_class_and_a_person_can_still_keep_it_for_themselves(client, people):
    org = people["org_id"]
    r = client.post("/api/reserved/org", json={"relax_class_id": "send_external_message"}, headers=h("alice"))
    assert r.status_code == 201, r.text
    assert run("test.send_message", org, ["alice", "bob"], "Tell the vendor").status == gate.ALLOWED
    assert client.post("/api/reserved/mine", json={"class_id": "send_external_message"},
                       headers=h("bob")).status_code == 201
    held = run("test.send_message", org, ["alice", "bob"], "Tell the vendor")
    assert held.status == gate.HELD and [m.user_id for m in held.matches] == ["bob"]
    assert run("test.send_message", org, ["alice", "carol"], "Tell the vendor").status == gate.ALLOWED  # not hers
def test_removing_a_personal_entry_applies_to_later_checks(client, people):
    org = people["org_id"]
    client.post("/api/reserved/org", json={"relax_class_id": "send_external_message"}, headers=h("alice"))
    entry = client.post("/api/reserved/mine", json={"class_id": "send_external_message"}, headers=h("bob")).json()
    before = run("test.send_message", org, ["bob"], "Tell the vendor")
    assert client.delete(f"/api/reserved/mine/{entry['id']}", headers=h("bob")).status_code == 200
    assert before.status == gate.HELD  # a result already handed out does not change
    assert run("test.send_message", org, ["bob"], "Tell the vendor").status == gate.ALLOWED
def test_a_personal_rule_holds_a_step_it_covers_and_lets_others_through(client, people):
    org = people["org_id"]
    client.post("/api/reserved/org", json={"relax_class_id": "send_external_message"}, headers=h("alice"))
    assert client.post("/api/reserved/mine", json={"rule": "Never commit us to anything with exclusivity"},
                       headers=h("bob")).status_code == 201
    held = run("test.send_message", org, ["bob"], "Send the exclusivity clause to the vendor")
    assert held.status == gate.HELD and held.matches[0].source == "rule" and held.matches[0].user_id == "bob"
    assert run("test.send_message", org, ["bob"], "Send the meeting notes to the board").status == gate.ALLOWED
    assert run("test.send_message", org, ["carol"], "Send the exclusivity clause to the vendor").status == gate.ALLOWED
def test_a_rule_with_nothing_to_read_holds(client, people):
    org = people["org_id"]
    client.post("/api/reserved/org", json={"relax_class_id": "send_external_message"}, headers=h("alice"))
    client.post("/api/reserved/mine", json={"rule": "Never commit us to anything with exclusivity"}, headers=h("bob"))
    assert run("test.send_message", org, ["bob"], "").status == gate.HELD
def test_an_organization_rule_applies_to_everyone(client, people):
    org = people["org_id"]
    client.post("/api/reserved/org", json={"relax_class_id": "send_external_message"}, headers=h("alice"))
    assert client.post("/api/reserved/org", json={"rule": "Nothing that mentions the merger leaves the building"},
                       headers=h("alice")).status_code == 201
    for who in ("alice", "carol"):
        assert run("test.send_message", org, [who], "Send the merger timeline to the bank").status == gate.HELD
    assert run("test.send_message", org, ["carol"], "Send the lunch menu to the caterer").status == gate.ALLOWED
def test_a_judge_that_fails_holds_the_step(client, people):
    class Broken:
        async def structured(self, **_):
            raise RuntimeError("model down")
    org = people["org_id"]
    client.post("/api/reserved/org", json={"relax_class_id": "send_external_message"}, headers=h("alice"))
    client.post("/api/reserved/mine", json={"rule": "Always run anything about pricing past me"}, headers=h("bob"))
    r = run("test.send_message", org, ["bob"], "Book a room", llm=Broken())
    assert r.status == gate.HELD and r.matches[0].source == "rule"
def test_a_judge_that_forgets_a_rule_holds_the_step(client, people):
    from app.reserved.judge import RuleVerdicts
    class Silent:
        async def structured(self, *, schema, **_):
            return RuleVerdicts(verdicts=[])
    org = people["org_id"]
    client.post("/api/reserved/org", json={"relax_class_id": "send_external_message"}, headers=h("alice"))
    client.post("/api/reserved/mine", json={"rule": "Always run anything about pricing past me"}, headers=h("bob"))
    assert run("test.send_message", org, ["bob"], "Book a room", llm=Silent()).status == gate.HELD
def test_an_erased_persons_rules_are_gone(client, people):
    org = people["org_id"]
    client.post("/api/reserved/org", json={"relax_class_id": "send_external_message"}, headers=h("alice"))
    client.post("/api/reserved/mine", json={"rule": "Never commit us to anything with exclusivity"}, headers=h("bob"))
    assert client.post("/api/org/members/bob/erase", headers=h("alice")).status_code == 200
    with session_scope() as s:
        assert s.exec(select(ReservedEntry).where(ReservedEntry.user_id == "bob")).all() == []
# ----------------------------------------------------------------------------------------------- the API
def test_my_list_shows_every_class_and_the_floor_is_not_removable(client, people):
    data = client.get("/api/reserved", headers=h("bob")).json()
    by = {c["id"]: c for c in data["classes"]}
    assert set(by) == set(registry.REGISTRY)
    assert {k for k, c in by.items() if c["state"] == "floor"} == FLOOR
    assert all(c["on"] for c in by.values()) and all(not c["removable_by_me"] for c in by.values())
    assert data["my_rules"] == [] and data["org_rules"] == []
def test_nobody_can_add_relax_or_remove_a_floor_class(client, people):
    for cid in FLOOR:
        assert client.post("/api/reserved/mine", json={"class_id": cid}, headers=h("bob")).status_code == 409
        assert client.post("/api/reserved/org", json={"relax_class_id": cid}, headers=h("alice")).status_code == 409
    with session_scope() as s:
        assert s.exec(select(ReservedEntry)).all() == []
def test_input_is_validated(client, people):
    assert client.post("/api/reserved/mine", json={}, headers=h("bob")).status_code == 422
    assert client.post("/api/reserved/mine", json={"class_id": "delete_data", "rule": "x y z"},
                       headers=h("bob")).status_code == 422
    assert client.post("/api/reserved/mine", json={"class_id": "walk_the_dog"}, headers=h("bob")).status_code == 422
    assert client.post("/api/reserved/mine", json={"rule": "  "}, headers=h("bob")).status_code == 422
    assert client.post("/api/reserved/mine", json={"rule": "x" * 501}, headers=h("bob")).status_code in (409, 422)
def test_a_class_that_is_already_on_for_the_organization_cannot_be_added_twice(client, people):
    assert client.post("/api/reserved/mine", json={"class_id": "sign_document"}, headers=h("bob")).status_code == 409
def test_only_admins_change_the_organization_list(client, people):
    assert client.post("/api/reserved/org", json={"relax_class_id": "delete_data"}, headers=h("bob")).status_code == 403
    assert client.post("/api/reserved/org", json={"rule": "No exceptions"}, headers=h("carol")).status_code == 403
    entry = client.post("/api/reserved/org", json={"relax_class_id": "delete_data"}, headers=h("alice")).json()
    assert client.delete(f"/api/reserved/org/{entry['id']}", headers=h("bob")).status_code == 403
    assert client.post("/api/reserved/org", json={"relax_class_id": "delete_data"}, headers=h("alice")).status_code == 409
    by = {c["id"]: c for c in client.get("/api/reserved", headers=h("bob")).json()["classes"]}
    assert by["delete_data"]["state"] == "relaxed" and by["delete_data"]["on"] is False
    assert client.delete(f"/api/reserved/org/{entry['id']}", headers=h("alice")).status_code == 200  # reinstated
    by = {c["id"]: c for c in client.get("/api/reserved", headers=h("bob")).json()["classes"]}
    assert by["delete_data"]["state"] == "org" and by["delete_data"]["on"] is True
def test_a_person_can_remove_only_their_own_entries(client, people):
    client.post("/api/reserved/org", json={"relax_class_id": "delete_data"}, headers=h("alice"))
    entry = client.post("/api/reserved/mine", json={"class_id": "delete_data"}, headers=h("bob")).json()
    assert client.delete(f"/api/reserved/mine/{entry['id']}", headers=h("carol")).status_code == 403
    assert client.delete(f"/api/reserved/mine/{entry['id']}", headers=h("alice")).status_code == 403  # an admin too
    assert client.delete(f"/api/reserved/mine/{entry['id']}", headers=h("bob")).status_code == 200
    assert client.delete(f"/api/reserved/mine/{entry['id']}", headers=h("bob")).status_code == 404
    assert client.delete("/api/reserved/mine/nope", headers=h("bob")).status_code == 404
def test_a_personal_rule_is_private_to_its_author(client, people):
    text = "Never agree to a price I have not seen"
    created = client.post("/api/reserved/mine", json={"rule": text}, headers=h("bob")).json()
    assert created["rule"] == text
    assert [r["text"] for r in client.get("/api/reserved", headers=h("bob")).json()["my_rules"]] == [text]
    for other in ("alice", "carol", "dana"):
        assert client.get("/api/reserved", headers=h(other)).json()["my_rules"] == []
    with session_scope() as s:
        row = s.get(ReservedEntry, created["id"])
        assert crypto.is_sealed(row.rule_sealed) and row.rule_text is None and text not in json.dumps(row.rule_sealed)
def test_the_audit_log_records_changes_without_the_text_of_a_rule(client, people):
    text = "Never agree to a price I have not seen"
    client.post("/api/reserved/org", json={"relax_class_id": "delete_data"}, headers=h("alice"))
    client.post("/api/reserved/mine", json={"class_id": "delete_data"}, headers=h("bob"))
    rule = client.post("/api/reserved/mine", json={"rule": text}, headers=h("bob")).json()
    client.delete(f"/api/reserved/mine/{rule['id']}", headers=h("bob"))
    events = client.get("/api/org/audit", headers=h("alice")).json()
    types = [e["event_type"] for e in events]
    assert {"reserved_class_relaxed", "reserved_entry_added", "reserved_entry_removed"} <= set(types)
    assert text not in json.dumps(events)
    assert client.get("/api/org/audit/verify", headers=h("dana")).json()["ok"]
def test_a_persons_export_includes_their_list(client, people):
    client.post("/api/reserved/org", json={"relax_class_id": "delete_data"}, headers=h("alice"))
    client.post("/api/reserved/mine", json={"class_id": "delete_data"}, headers=h("bob"))
    client.post("/api/reserved/mine", json={"rule": "Never agree to a price I have not seen"}, headers=h("bob"))
    export = client.get("/api/me/export", headers=h("bob")).json()
    kinds = sorted((e["class_id"] is not None, e["rule"] is not None) for e in export["reserved_entries"])
    assert kinds == [(False, True), (True, False)]
def test_a_list_has_a_size_limit(client, people):
    client.post("/api/reserved/org", json={"relax_class_id": "delete_data"}, headers=h("alice"))
    with session_scope() as s:
        for n in range(service.MAX_PERSONAL_ENTRIES):
            s.add(ReservedEntry(org_id=people["org_id"], tier="personal", user_id="bob", created_by="bob",
                                rule_sealed=crypto.seal("bob", f"rule {n}")))
        s.commit()
    assert client.post("/api/reserved/mine", json={"class_id": "delete_data"}, headers=h("bob")).status_code == 409
def test_anonymous_requests_are_refused(client, people):
    assert client.get("/api/reserved").status_code == 401
# ----------------------------------------------------------------------------------------------- structural guards
def _closes_decisions(tree: ast.AST) -> bool:
    """True when the module assigns status "decided" (plain, tuple unpack or keyword)."""
    def is_status(t: ast.AST) -> bool:
        return isinstance(t, ast.Attribute) and t.attr == "status"
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if is_status(target) and isinstance(node.value, ast.Constant) and node.value.value == "decided":
                    return True
                if isinstance(target, ast.Tuple) and isinstance(node.value, ast.Tuple):
                    for t, v in zip(target.elts, node.value.elts):
                        if is_status(t) and isinstance(v, ast.Constant) and v.value == "decided":
                            return True
        if isinstance(node, ast.keyword) and node.arg == "status" and isinstance(node.value, ast.Constant) \
                and node.value.value == "decided":
            return True
    return False
@pytest.mark.parametrize("source", [
    'd.status = "decided"',
    'd.status, d.phase = "decided", "idle"',
    's.execute(update(Decision).values(status="decided"))',
])
def test_the_decision_scanner_catches_each_way_of_closing_a_decision(source):
    assert _closes_decisions(ast.parse(source))
def test_the_decision_scanner_ignores_reads():
    assert not _closes_decisions(ast.parse('if d.status == "decided":\n    pass'))
def test_only_the_decision_service_can_close_a_decision():
    """Floor class `decide`: the one place that marks a decision decided is services/decisions.py (card, vote,
    takeover). New code, including flows, must go through it."""
    offenders = []
    for path in APP.rglob("*.py"):
        if "__pycache__" in path.parts:
            continue
        if _closes_decisions(ast.parse(path.read_text(encoding="utf-8-sig"))):
            offenders.append(path.relative_to(APP).as_posix())
    assert offenders == ["services/decisions.py"]
def test_the_floor_is_not_reachable_through_the_service_layer():
    """service.py has no function that writes a floor class into an entry."""
    for fn in (service.add_personal_class, service.relax_class):
        with pytest.raises(Exception) as e:  # noqa: PT011 - FloorEntry derives from Conflict
            fn(None, "org", "u", "decide")  # type: ignore[arg-type]
        assert "cannot be changed" in str(e.value) or "always reserved" in str(e.value)
