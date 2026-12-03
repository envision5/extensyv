"""Slack: Web API calls, request signing (v0), and the Block Kit messages for decision cards and check-ins."""
from __future__ import annotations

import hashlib
import hmac
import time
from typing import Any

from ..config import get_settings
from .http import ProviderError, call

MAX_SKEW = 300  # seconds; Slack's recommendation, also blocks replays


def verify_signature(body: bytes, timestamp: str | None, signature: str | None, secret: str | None = None,
                     now: float | None = None) -> bool:
    secret = secret if secret is not None else get_settings().slack_signing_secret
    if not secret or not timestamp or not signature:
        return False
    try:
        ts = int(timestamp)
    except ValueError:
        return False
    if abs((now or time.time()) - ts) > MAX_SKEW:
        return False
    base = b"v0:" + timestamp.encode() + b":" + body
    expected = "v0=" + hmac.new(secret.encode(), base, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


async def api(method: str, token: str, *, json: dict[str, Any] | None = None,
              params: dict[str, Any] | None = None) -> dict[str, Any]:
    url = f"{get_settings().slack_api_url}/{method}"
    if json is not None:
        body = await call("slack", "POST", url, token=token, json=json,
                          headers={"Content-Type": "application/json; charset=utf-8"})
    else:
        body = await call("slack", "GET", url, token=token, params=params)
    if not body.get("ok"):
        err = str(body.get("error", "unknown_error"))
        raise ProviderError("slack", err, 400, retryable=err in ("ratelimited", "internal_error", "fatal_error"))
    return body


async def lookup_by_email(token: str, email: str) -> str | None:
    try:
        body = await api("users.lookupByEmail", token, params={"email": email})
    except ProviderError as e:
        if "users_not_found" in str(e):
            return None
        raise
    return (body.get("user") or {}).get("id")


async def user_email(token: str, slack_user_id: str) -> str | None:
    """The e-mail Slack holds for the user (workspace-verified), or None for bots and guests without one."""
    body = await api("users.info", token, params={"user": slack_user_id})
    u = body.get("user") or {}
    if u.get("deleted") or u.get("is_bot"):
        return None
    email = (u.get("profile") or {}).get("email")
    return email.lower() if email else None


# ----------------------------------------------------------------------------------------------- Block Kit
def _text(s: str, limit: int = 2900) -> str:
    s = s or ""
    return s if len(s) <= limit else s[: limit - 1] + "\u2026"


def _esc(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def card_blocks(view: dict[str, Any], link: str) -> list[dict[str, Any]]:
    """Summary, recommendation, strongest objection, then Approve / Object / Open in Extensyv. Slack buttons cannot be
    disabled, so an option with commit blockers gets no Approve button and the blockers are listed instead."""
    p = view["payload"]
    blocks: list[dict[str, Any]] = [
        {"type": "header", "text": {"type": "plain_text", "text": _text(f"Decision needed: {view['decision_title']}", 150)}},
        {"type": "context", "elements": [{"type": "mrkdwn", "text": _esc(view.get("extensyv_title", ""))}]},
        {"type": "section", "text": {"type": "mrkdwn", "text": _text(f"*Summary*\n{_esc(p.get('summary', ''))}")}},
        {"type": "section", "text": {"type": "mrkdwn",
                                     "text": _text(f"*Recommendation*\n{_esc(p.get('recommendation', ''))}")}},
        {"type": "section", "text": {"type": "mrkdwn",
                                     "text": _text(f"*Strongest objection*\n{_esc(p.get('strongest_objection', ''))}")}},
    ]
    if view["status"] != "pending":
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn", "text": f"This card is {view['status']}."}]})
        blocks.append({"type": "actions", "elements": [_open_button(link)]})
        return blocks
    buttons: list[dict[str, Any]] = []
    blocked_notes = []
    for opt in p.get("options", []):
        if opt.get("id") != "approve" or not opt.get("option_id"):
            continue
        reasons = view.get("blockers", {}).get(opt["option_id"]) or []
        if reasons:
            blocked_notes.append(f":no_entry: *{_esc(opt['label'])}* cannot be approved yet: " +
                                 "; ".join(_esc(r) for r in reasons))
            continue
        buttons.append({"type": "button", "style": "primary", "action_id": f"approve:{opt['option_id']}",
                        "text": {"type": "plain_text", "text": _text(opt["label"], 75)},
                        "value": f"{view['id']}|{opt['option_id']}"})
    if blocked_notes:
        blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": _text("\n".join(blocked_notes))}})
    buttons.append({"type": "button", "action_id": "object", "text": {"type": "plain_text", "text": "Object"},
                    "value": view["id"]})
    buttons.append(_open_button(link))
    blocks.append({"type": "actions", "block_id": f"card:{view['id']}", "elements": buttons[:25]})
    return blocks


def _open_button(link: str) -> dict[str, Any]:
    return {"type": "button", "action_id": "open", "text": {"type": "plain_text", "text": "Open in Extensyv"},
            "url": link}


def result_blocks(view: dict[str, Any], link: str, outcome: str) -> list[dict[str, Any]]:
    blocks = [b for b in card_blocks({**view, "status": "answered"}, link) if b["type"] != "actions"
              and not (b["type"] == "context" and "This card is" in str(b))]
    blocks.append({"type": "section", "text": {"type": "mrkdwn", "text": f":white_check_mark: {_esc(outcome)}"}})
    blocks.append({"type": "actions", "elements": [_open_button(link)]})
    return blocks


def object_modal(card_id: str, channel: str | None, ts: str | None, title: str) -> dict[str, Any]:
    return {"type": "modal", "callback_id": "extensyv_object", "private_metadata": f"{card_id}|{channel or ''}|{ts or ''}",
            "title": {"type": "plain_text", "text": "Object"}, "submit": {"type": "plain_text", "text": "Send"},
            "close": {"type": "plain_text", "text": "Cancel"},
            "blocks": [{"type": "section", "text": {"type": "mrkdwn", "text": _text(f"*{_esc(title)}*", 300)}},
                       {"type": "input", "block_id": "note", "label": {"type": "plain_text",
                                                                       "text": "Tell your agent why"},
                        "element": {"type": "plain_text_input", "action_id": "value", "multiline": True,
                                    "max_length": 2000}}]}


def checkin_blocks(checkin_id: str, question: str, link: str, answered: str | None = None) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = [
        {"type": "section", "text": {"type": "mrkdwn", "text": _text(f"*Check-in*\n{_esc(question)}")}}]
    if answered is not None:
        blocks.append({"type": "context", "elements": [{"type": "mrkdwn",
                                                        "text": _text(f"Your answer: {_esc(answered)}", 2000)}]})
        return blocks
    blocks += [{"type": "input", "block_id": "answer", "dispatch_action": False,
                "label": {"type": "plain_text", "text": "Your answer"},
                "element": {"type": "plain_text_input", "action_id": "value", "multiline": True, "max_length": 2000}},
               {"type": "actions", "elements": [
                   {"type": "button", "style": "primary", "action_id": "checkin_answer", "value": checkin_id,
                    "text": {"type": "plain_text", "text": "Send answer"}}, _open_button(link)]}]
    return blocks
