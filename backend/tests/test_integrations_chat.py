"""Integrations: decision cards and check-ins as interactive Slack (Block Kit) and Teams (Adaptive Card) messages,
and the answers that come back through signed requests."""
from __future__ import annotations

import json
import re
import sys
import types
from urllib.parse import unquote, urlencode

from sqlmodel import select

from app.db import session_scope
from app.integrations import chat, slack
from app.models import IntegrationJob, IntegrationLink, LedgerEvent
from app.services import cards as cards_svc
from app.services import hooks
from tests.conftest import h, lock_everyone_and_start, wait_card

from .test_integrations_fakes import (  # noqa: F401
    ORG,
    SERVICE_URL,
    FakeBotFramework,
    activity,
    body,
    connect,
    fake,
    run_jobs,
    slack_headers,
)

EMAILS = {"UALICE": "alice@acme.example", "UBOB": "bob@acme.example"}


def _slack_fakes(fake) -> dict:
    sent: dict = {"posts": [], "updates": [], "ephemeral": [], "views": []}
    by_email = {v: k for k, v in EMAILS.items()}
    fake.on("GET", r"https://slack\.com/api/users\.lookupByEmail")(lambda r: (
        {"ok": True, "user": {"id": by_email[r.url.params["email"]]}} if r.url.params["email"] in by_email
        else {"ok": False, "error": "users_not_found"}))
    fake.on("GET", r"https://slack\.com/api/users\.info")(lambda r: {
        "ok": True, "user": {"id": r.url.params["user"], "profile": {"email": EMAILS.get(r.url.params["user"])}}})

    def post(r):
        sent["posts"].append(body(r))
        return {"ok": True, "channel": "D" + body(r)["channel"], "ts": f"17000.{len(sent['posts'])}"}
    fake.on("POST", r"https://slack\.com/api/chat\.postMessage")(post)
    for name, key in (("chat.update", "updates"), ("chat.postEphemeral", "ephemeral"), ("views.open", "views")):
        fake.on("POST", r"https://slack\.com/api/" + re.escape(name))(
            lambda r, key=key: (sent[key].append(body(r)), {"ok": True})[1])
    return sent


def _interact(client, payload: dict, *, signed: bool = True):
    raw = urlencode({"payload": json.dumps(payload)}).encode()
    headers = slack_headers(raw) if signed else {"Content-Type": "application/x-www-form-urlencoded"}
    return client.post("/integrations/slack/interactions", content=raw, headers=headers)


def _block_action(user: str, action_id: str, value: str, ts: str = "17000.1", state: dict | None = None) -> dict:
    p = {"type": "block_actions", "team": {"id": "T1"}, "user": {"id": user, "team_id": "T1"},
         "trigger_id": "trig-1", "container": {"type": "message", "channel_id": "DUALICE", "message_ts": ts},
         "channel": {"id": "DUALICE"}, "actions": [{"action_id": action_id, "value": value, "type": "button"}]}
    if state is not None:
        p["state"] = {"values": state}
    return p


def _buttons(blocks: list[dict]) -> list[str]:
    return [e["action_id"] for b in blocks if b["type"] == "actions" for e in b["elements"]]


def test_slack_decision_card_blockers_authority_and_approve(client, demo, fake):
    sent = _slack_fakes(fake)
    connect("slack", account_id="T1", meta={"bot_user_id": "UBOT"}, access="xoxb-bot")
    mid, acme = demo["id"], demo["decisions"]["Acme renewal"]
    lock_everyone_and_start(client, mid)
    card = wait_card(client, "alice", acme["id"])
    hooks.emit("card_created", card_id=card["id"], decision_id=acme["id"], user_id="alice")
    hooks.emit("card_created", card_id=card["id"], decision_id=acme["id"], user_id="alice")  # one message only
    run_jobs()
    mine = [p for p in sent["posts"] if f"card={card['id']}" in json.dumps(p["blocks"])]  # cards.py emits too
    assert len(mine) == 1
    msg = mine[0]
    assert msg["channel"] == "UALICE" and msg["text"] == "Decision needed: Acme renewal"
    text = json.dumps(msg["blocks"])
    assert "*Summary*" in text and "*Recommendation*" in text and "*Strongest objection*" in text
    assert card["payload"]["strongest_objection"][:40].replace("&", "&amp;") in text
    # legal has not signed off: Slack cannot disable buttons, so Approve is replaced by the reasons
    assert not [a for a in _buttons(msg["blocks"]) if a.startswith("approve:")]
    assert "cannot be approved yet" in text and "legal" in text.lower()
    assert {"object", "open"} <= set(_buttons(msg["blocks"]))
    with session_scope() as s:
        link = s.exec(select(IntegrationLink).where(IntegrationLink.kind == "message",
                                                    IntegrationLink.local_id == f"card:{card['id']}")).one()
        assert link.meta["channel"] == "DUALICE"

    # unsigned requests are refused
    assert _interact(client, _block_action("UALICE", "approve:beta-12", f"{card['id']}|beta-12"),
                     signed=False).status_code == 401
    # Bob is mapped by his Slack e-mail, but he is not the decider: the authority layer refuses and it is ledgered
    assert _interact(client, _block_action("UBOB", "approve:beta-12", f"{card['id']}|beta-12")).status_code == 200
    assert "Not allowed" in sent["ephemeral"][-1]["text"] and sent["ephemeral"][-1]["user"] == "UBOB"
    with session_scope() as s:
        denied = s.exec(select(LedgerEvent).where(LedgerEvent.event_type == "authority_denied")).all()
        assert any(e.actor_id == "bob" and e.payload.get("card_id") == card["id"] for e in denied)
    assert client.get(f"/api/decisions/{acme['id']}", headers=h("alice")).json()["status"] != "decided"

    # Object opens a modal; an empty note is refused inside the modal
    _interact(client, _block_action("UALICE", "object", card["id"]))
    modal = sent["views"][-1]["view"]
    assert modal["callback_id"] == "extensyv_object" and modal["private_metadata"].startswith(card["id"])
    sub = {"type": "view_submission", "team": {"id": "T1"}, "user": {"id": "UALICE"},
           "view": {**modal, "state": {"values": {"note": {"value": {"value": "  "}}}}}}
    r = _interact(client, sub)
    assert r.json()["response_action"] == "errors" and "object" in r.json()["errors"]["note"].lower()

    # once legal signs off, the card offers Approve, and approving in Slack decides
    assert client.post(f"/api/decisions/{acme['id']}/signoffs", headers=h("carol"),
                       json={"role": "legal"}).status_code == 201
    with session_scope() as s:
        view = cards_svc.view(s, cards_svc.get_card(s, card["id"]))
    assert "approve:beta-12" in _buttons(slack.card_blocks(view, chat.card_link(card["id"])))
    assert _interact(client, _block_action("UALICE", "approve:beta-12", f"{card['id']}|beta-12")).status_code == 200
    d = client.get(f"/api/decisions/{acme['id']}", headers=h("alice")).json()
    assert d["status"] == "decided" and d["chosen_option_id"] == "beta-12", d
    upd = sent["updates"][-1]
    assert upd["channel"] == "DUALICE" and upd["ts"] == "17000.1" and "approved by Alice Chen" in upd["text"]
    assert not [a for a in _buttons(upd["blocks"]) if a.startswith("approve:")]  # the answered card has no buttons


def _knowledge(monkeypatch) -> list[tuple]:
    answers: list[tuple] = []
    mod = sys.modules.get("app.services.knowledge")
    if mod is None:
        mod = types.ModuleType("app.services.knowledge")
        monkeypatch.setitem(sys.modules, "app.services.knowledge", mod)
        import app.services
        monkeypatch.setattr(app.services, "knowledge", mod, raising=False)
    monkeypatch.setattr(mod, "get_checkin", lambda s, cid: {"id": cid, "org_id": ORG, "extensyv_id": None,
                                                            "question": "Did Acme send the redlines?"}, raising=False)
    monkeypatch.setattr(mod, "answer_checkin", lambda s, cid, uid, a: answers.append((cid, uid, a)), raising=False)
    return answers


def test_slack_checkin_reply(client, people, fake, monkeypatch):
    answers = _knowledge(monkeypatch)
    sent = _slack_fakes(fake)
    connect("slack", account_id="T1", access="xoxb-bot")
    hooks.emit("checkin_created", checkin_id="ci-1", user_id="alice")
    run_jobs()
    blocks = sent["posts"][0]["blocks"]
    assert "Did Acme send the redlines?" in json.dumps(blocks)
    assert any(b["type"] == "input" and b["block_id"] == "answer" for b in blocks)
    state = {"answer": {"value": {"type": "plain_text_input", "value": "Yes, on Monday"}}}
    _interact(client, _block_action("UALICE", "checkin_answer", "ci-1", state=state))
    assert answers == [("ci-1", "alice", "Yes, on Monday")]
    assert "Your answer: Yes, on Monday" in json.dumps(sent["updates"][-1]["blocks"])


def test_teams_card_with_disabled_approve_object_and_checkin(client, demo, fake, monkeypatch):
    answers = _knowledge(monkeypatch)
    bf = FakeBotFramework(fake)
    sent: list = []
    members = {"29:alice": "alice@acme.example", "29:bob": "bob@acme.example"}

    @fake.on("GET", r"https://smba\.trafficmanager\.net/emea/v3/conversations/.+/members/.+")
    def member(r):
        mid_ = unquote(str(r.url).rsplit("/", 1)[1])
        assert r.headers["authorization"] == "Bearer bot-token"
        return {"id": mid_, "aadObjectId": "aad-" + mid_[3:], "email": members[mid_], "tenantId": "tenant-1"}

    @fake.on("POST", r"https://smba\.trafficmanager\.net/emea/v3/conversations/.+/activities")
    def send(r):
        sent.append((unquote(str(r.url)), body(r)))
        return {"id": f"msg-{len(sent)}"}

    def post(act: dict):
        return client.post("/integrations/teams/messages", json=act, headers={"Authorization": f"Bearer {bf.token()}"})
    assert client.post("/api/integrations/teams/connect", json={"tenant_id": "tenant-1"},
                       headers=h("alice")).status_code == 200
    # Alice installs the app: the bot learns her personal conversation (mapped by her Teams e-mail)
    assert post(activity("conversationUpdate")).status_code == 200
    with session_scope() as s:
        link = s.exec(select(IntegrationLink).where(IntegrationLink.provider == "teams",
                                                    IntegrationLink.kind == "user")).one()
        assert (link.local_id, link.external_id) == ("alice", "aad-alice")
        assert link.meta["conversation_id"] == "a:conv-alice" and link.meta["service_url"] == SERVICE_URL.rstrip("/")
    other_tenant = activity("conversationUpdate", tenant="tenant-2")
    assert post(other_tenant).status_code == 200  # valid token, but no organization connected that tenant
    with session_scope() as s:
        assert len(s.exec(select(IntegrationLink)).all()) == 1

    mid, acme = demo["id"], demo["decisions"]["Acme renewal"]
    lock_everyone_and_start(client, mid)
    card = wait_card(client, "alice", acme["id"])
    hooks.emit("card_created", card_id=card["id"], decision_id=acme["id"], user_id="alice")
    run_jobs()
    url, msg = sent[0]
    assert "/v3/conversations/a:conv-alice/activities" in url
    ac = msg["attachments"][0]
    assert ac["contentType"] == "application/vnd.microsoft.card.adaptive"
    approve = [a for a in ac["content"]["actions"] if a.get("verb") == "approve"]
    assert approve and all(a["isEnabled"] is False for a in approve)  # blocked by the legal sign-off
    assert any(b.get("id") == "note" for b in ac["content"]["body"])

    def invoke(user: str, verb: str, data: dict):
        return post(activity("invoke", user=user, name="adaptiveCard/action",
                             value={"action": {"type": "Action.Execute", "verb": verb, "data": data}}))
    r = invoke("alice", "approve", {"card_id": card["id"], "option_id": "acme-18"})
    assert r.status_code == 200 and r.json()["type"] == "application/vnd.microsoft.card.adaptive"
    assert "legal" in r.json()["value"]["body"][0]["text"].lower()  # the refusal is shown on the card
    r = invoke("bob", "object", {"card_id": card["id"], "note": "too long"})
    assert "Not allowed" in json.dumps(r.json())
    r = invoke("alice", "object", {"card_id": card["id"], "note": "Get a 12-month option with an exit clause."})
    assert "Objection sent" in json.dumps(r.json()["value"])
    assert client.get(f"/api/cards/{card['id']}", headers=h("alice")).json()["response"] == "object"

    hooks.emit("checkin_created", checkin_id="ci-9", user_id="alice")
    run_jobs()
    checkin_card = sent[-1][1]["attachments"][0]["content"]
    assert "Did Acme send the redlines?" in json.dumps(checkin_card)
    r = invoke("alice", "checkin_answer", {"checkin_id": "ci-9", "answer": "Not yet"})
    assert answers == [("ci-9", "alice", "Not yet")] and "Your answer: Not yet" in json.dumps(r.json())
    with session_scope() as s:
        kinds = {j.kind: j.status for j in s.exec(select(IntegrationJob)).all()}
        assert kinds["chat_card"] == "done" and kinds["chat_checkin"] == "done"
