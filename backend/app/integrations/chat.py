"""Decision cards and check-ins in Slack and Microsoft Teams, and the answers that come back.

Sending: `card_created` / `checkin_created` hooks queue `chat_card` / `chat_checkin` jobs for every connected chat
provider. Slack users are found with users.lookupByEmail; Teams users need a personal conversation with the bot
(captured when they install the app or message it).
Receiving: the HTTP layer verifies the request (Slack v0 signature, Bot Framework JWT) before calling in here. The
actor is then mapped to an Extensyv user by the e-mail address Slack or Teams holds for them, and must be an active
member of the organization that owns the workspace / tenant connection. cards.respond() applies the same authority
checks as the web app.
"""
from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

from sqlmodel import Session, select

from .. import tenancy
from ..config import get_settings
from ..db import session_scope
from ..models import Card, IntegrationConnection, IntegrationJob, IntegrationLink, Extensyv, Membership, User
from ..orchestrator.authority import AuthorityError
from ..services.errors import ServiceError
from ..util import utcnow
from . import connections, jobs, slack, teams
from .http import ProviderError

if TYPE_CHECKING:  # pragma: no cover
    from ..runtime import Runtime

log = logging.getLogger("extensyv.integrations")


def card_link(card_id: str) -> str:
    return f"{get_settings().public_url.rstrip('/')}/inbox?card={card_id}"


def checkin_link() -> str:
    return f"{get_settings().public_url.rstrip('/')}/inbox"


# ----------------------------------------------------------------------------------------------- links
def get_link(s: Session, org_id: str, provider: str, kind: str, local_id: str) -> IntegrationLink | None:
    return s.exec(select(IntegrationLink).where(IntegrationLink.org_id == org_id, IntegrationLink.provider == provider,
                                                IntegrationLink.kind == kind,
                                                IntegrationLink.local_id == local_id)).first()


def put_link(s: Session, org_id: str, provider: str, kind: str, local_id: str, external_id: str,
             meta: dict[str, Any]) -> IntegrationLink:
    link = get_link(s, org_id, provider, kind, local_id) or IntegrationLink(
        org_id=org_id, provider=provider, kind=kind, local_id=local_id, external_id=external_id)
    link.external_id, link.meta, link.updated_at = external_id, {**(link.meta or {}), **meta}, utcnow()
    s.add(link)
    s.commit()
    return link


def _member_by_email(s: Session, org_id: str, email: str | None) -> User | None:
    if not email:
        return None
    u = s.exec(select(User).where(User.email == email.strip().lower(), User.status == "active")).first()
    if u is None:
        return None
    m = s.exec(select(Membership).where(Membership.org_id == org_id, Membership.user_id == u.id,
                                        Membership.status == "active")).first()
    return u if m else None


# ----------------------------------------------------------------------------------------------- hooks
def _chat_connections(s: Session, org_id: str) -> list[str]:
    return [p for p in ("slack", "teams") if connections.active(s, org_id, p)]


def on_card_created(card_id: str, decision_id: str | None = None, user_id: str | None = None, **_: Any) -> None:
    with session_scope() as s:
        card = s.get(Card, card_id)
        m = s.get(Extensyv, card.extensyv_id) if card else None
        if m is None:
            return
        from ..pings.prefs import has_custom  # a person who set their own ladder is reached by the ladder, not at once
        if has_custom(m.org_id, user_id or card.user_id):
            return
        with tenancy.as_tenant(m.org_id):
            for p in _chat_connections(s, m.org_id):
                jobs.enqueue(m.org_id, "chat_card", provider=p, target_id=card_id, s=s, once=True,
                             payload={"card_id": card_id, "user_id": user_id or card.user_id})


def load_checkin(checkin_id: str, user_id: str | None = None) -> dict[str, Any] | None:
    """The check-in as {org_id, question, extensyv_id}, read through the knowledge workstream (absent: None)."""
    try:
        from ..services import knowledge
    except ImportError:
        return None
    obj: Any = None
    with session_scope() as s:
        getter = getattr(knowledge, "get_checkin", None)
        if getter is not None:
            try:
                obj = getter(s, checkin_id)
            except Exception:  # noqa: BLE001
                obj = None
        if obj is None:
            from .. import models
            for name in ("Checkin", "CheckIn", "KnowledgeCheckin"):
                cls = getattr(models, name, None)
                if cls is not None:
                    obj = s.get(cls, checkin_id)
                    break
        if obj is None:
            return None
        get = (lambda k: obj.get(k)) if isinstance(obj, dict) else (lambda k: getattr(obj, k, None))
        question = next((get(k) for k in ("question", "prompt", "text", "title") if get(k)), "")
        org_id, extensyv_id = get("org_id"), get("extensyv_id")
        if not org_id and extensyv_id:
            m = s.get(Extensyv, extensyv_id)
            org_id = m.org_id if m else None
        if not org_id and user_id:
            rows = s.exec(select(Membership).where(Membership.user_id == user_id, Membership.status == "active")).all()
            org_id = rows[0].org_id if len(rows) == 1 else None
    if not org_id or not question:
        return None
    return {"org_id": org_id, "question": str(question)[:2000], "extensyv_id": extensyv_id}


def on_checkin_created(checkin_id: str, user_id: str, **_: Any) -> None:
    info = load_checkin(checkin_id, user_id)
    if info is None:
        return
    from ..pings.prefs import has_custom
    if has_custom(info["org_id"], user_id):
        return
    with tenancy.as_tenant(info["org_id"]), session_scope() as s:
        for p in _chat_connections(s, info["org_id"]):
            jobs.enqueue(info["org_id"], "chat_checkin", provider=p, target_id=checkin_id, s=s, once=True,
                         payload={"checkin_id": checkin_id, "user_id": user_id, "question": info["question"]})


# ----------------------------------------------------------------------------------------------- sending
async def _slack_user(conn_id: str, org_id: str, user: User, token: str) -> str:
    with session_scope() as s:
        link = get_link(s, org_id, "slack", "user", user.id)
        if link:
            return link.external_id
    slack_id = await slack.lookup_by_email(token, user.email or "")
    if not slack_id:
        raise jobs.Skip("this person has no Slack account with their Extensyv e-mail")
    with session_scope() as s:
        put_link(s, org_id, "slack", "user", user.id, slack_id, {"email": user.email})
    return slack_id


def _teams_secret(conn: IntegrationConnection) -> tuple[str, str, str]:
    st = get_settings()
    password = connections.secret_of(conn, "app-password") or st.teams_app_password
    tenant = conn.meta.get("tenant_id") if conn.meta.get("own_app") else None
    return conn.meta.get("app_id") or st.teams_app_id, password, tenant or st.teams_app_tenant


async def _teams_target(conn: IntegrationConnection, user_id: str) -> tuple[str, str, str]:
    """(bot token, service url, conversation id) of the person's chat with the bot."""
    with session_scope() as s:
        link = get_link(s, conn.org_id, "teams", "user", user_id)
    if link is None or not link.meta.get("service_url"):
        raise jobs.Skip("this person has not installed the Extensyv app in Teams")
    app_id, password, tenant = _teams_secret(conn)
    token = await teams.bot_token(app_id, password, tenant)
    conv = link.meta.get("conversation_id")
    if not conv:
        conv = await teams.create_personal_conversation(token, link.meta["service_url"], conn.account_id,
                                                        link.external_id, app_id)
        with session_scope() as s:
            put_link(s, conn.org_id, "teams", "user", user_id, link.external_id, {"conversation_id": conv})
    return token, link.meta["service_url"], conv


async def run_chat_card(job: IntegrationJob) -> dict[str, Any]:
    from ..services import cards as cards_svc
    with session_scope() as s:
        card = s.get(Card, job.payload["card_id"])
        if card is None or card.status != "pending":
            raise jobs.Skip("card is no longer pending")
        view = cards_svc.view(s, card)
        user = s.get(User, card.user_id)
        conn = connections.active(s, job.org_id, job.provider)
    if conn is None:
        raise jobs.Skip(f"{job.provider} is not connected")
    if user is None or user.status != "active" or not user.email:
        raise jobs.Skip("the card's recipient has no active account")
    link = card_link(card.id)
    if job.provider == "slack":
        token = await connections.access_token(conn.id)
        slack_id = await _slack_user(conn.id, job.org_id, user, token)
        body = await slack.api("chat.postMessage", token, json={
            "channel": slack_id, "text": f"Decision needed: {view['decision_title']}",
            "blocks": slack.card_blocks(view, link), "unfurl_links": False})
        with session_scope() as s:
            put_link(s, job.org_id, "slack", "message", f"card:{card.id}", body["ts"], {"channel": body["channel"]})
        return {"channel": body["channel"], "ts": body["ts"]}
    token, service_url, conv = await _teams_target(conn, user.id)
    activity_id = await teams.send_card(token, service_url, conv, teams.card_adaptive(view, link))
    with session_scope() as s:
        put_link(s, job.org_id, "teams", "message", f"card:{card.id}", activity_id,
                 {"conversation_id": conv, "service_url": service_url})
    return {"activity_id": activity_id}


async def run_chat_checkin(job: IntegrationJob) -> dict[str, Any]:
    p = job.payload
    with session_scope() as s:
        user = s.get(User, p["user_id"])
        conn = connections.active(s, job.org_id, job.provider)
    if conn is None:
        raise jobs.Skip(f"{job.provider} is not connected")
    if user is None or user.status != "active" or not user.email:
        raise jobs.Skip("the recipient has no active account")
    if job.provider == "slack":
        token = await connections.access_token(conn.id)
        slack_id = await _slack_user(conn.id, job.org_id, user, token)
        body = await slack.api("chat.postMessage", token, json={
            "channel": slack_id, "text": f"Check-in: {p['question'][:150]}",
            "blocks": slack.checkin_blocks(p["checkin_id"], p["question"], checkin_link())})
        with session_scope() as s:
            put_link(s, job.org_id, "slack", "message", f"checkin:{p['checkin_id']}", body["ts"],
                     {"channel": body["channel"], "question": p["question"]})
        return {"channel": body["channel"], "ts": body["ts"]}
    token, service_url, conv = await _teams_target(conn, user.id)
    activity_id = await teams.send_card(token, service_url, conv,
                                        teams.checkin_adaptive(p["checkin_id"], p["question"], checkin_link()))
    with session_scope() as s:
        put_link(s, job.org_id, "teams", "message", f"checkin:{p['checkin_id']}", activity_id,
                 {"conversation_id": conv, "service_url": service_url, "question": p["question"]})
    return {"activity_id": activity_id}


async def run_chat_ping(job: IntegrationJob) -> dict[str, Any]:
    """A short message with a link, for pings that are not cards or check-ins (a task, an approval, a plan to accept)."""
    p = job.payload
    with session_scope() as s:
        user = s.get(User, p["user_id"])
        conn = connections.active(s, job.org_id, job.provider)
    if conn is None:
        raise jobs.Skip(f"{job.provider} is not connected")
    if user is None or user.status != "active" or not user.email:
        raise jobs.Skip("the recipient has no active account")
    title, link = str(p["title"])[:150], p["link"]
    if job.provider == "slack":
        token = await connections.access_token(conn.id)
        slack_id = await _slack_user(conn.id, job.org_id, user, token)
        body = await slack.api("chat.postMessage", token, json={
            "channel": slack_id, "text": title, "unfurl_links": False, "blocks": [
                {"type": "section", "text": {"type": "mrkdwn", "text": slack._text(slack._esc(title))}},
                {"type": "actions", "elements": [slack._open_button(link)]}]})
        return {"channel": body["channel"], "ts": body["ts"]}
    token, service_url, conv = await _teams_target(conn, user.id)
    card = {"type": "AdaptiveCard", "version": "1.4", "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
            "body": [{"type": "TextBlock", "text": title, "weight": "Bolder", "wrap": True}],
            "actions": [{"type": "Action.OpenUrl", "title": "Open in Extensyv", "url": link}]}
    activity_id = await teams.send_card(token, service_url, conv, card)
    return {"activity_id": activity_id}
# ----------------------------------------------------------------------------------------------- answering
async def respond_card(rt: "Runtime", org_id: str, user_id: str, card_id: str, response: str,
                       option_id: str | None = None, note: str | None = None) -> tuple[bool, str, dict | None]:
    """cards.respond with the web app's tenant check. Returns (ok, message for the person, card view)."""
    from ..services import cards as cards_svc
    with tenancy.as_tenant(org_id):
        with session_scope() as s:
            card = s.get(Card, card_id)
            m = s.get(Extensyv, card.extensyv_id) if card else None
            if card is None or m is None or m.org_id != org_id:
                return False, "That card was not found.", None
            label = next((o["label"] for o in card.payload.get("options", []) if o.get("option_id") == option_id),
                         option_id or "")
        try:
            view = await cards_svc.respond(rt, card_id, user_id, response, option_id, (note or "").strip() or None)
        except AuthorityError as e:
            return False, f"Not allowed: {e.reason}", _view(card_id)
        except ServiceError as e:
            return False, e.message, _view(card_id)
    with session_scope() as s:
        name = (s.get(User, user_id).name if s.get(User, user_id) else user_id)
    outcome = f"{label} approved by {name}." if response == "approve" else "Objection sent: the agents deliberate again."
    return True, outcome, view


def _view(card_id: str) -> dict | None:
    from ..services import cards as cards_svc
    with session_scope() as s:
        card = s.get(Card, card_id)
        return cards_svc.view(s, card) if card else None


def answer_checkin(org_id: str, checkin_id: str, user_id: str, answer: str) -> tuple[bool, str]:
    answer = (answer or "").strip()
    if not answer:
        return False, "Type an answer first."
    try:
        from ..services import knowledge
        fn = knowledge.answer_checkin
    except (ImportError, AttributeError):
        return False, "Check-ins are not available on this server."
    try:
        with tenancy.as_tenant(org_id), session_scope() as s:
            fn(s, checkin_id, user_id, answer[:2000])
    except AuthorityError as e:
        return False, f"Not allowed: {e.reason}"
    except ServiceError as e:
        return False, e.message
    return True, "Thanks, your answer was recorded."


# ----------------------------------------------------------------------------------------------- Slack inbound
def slack_connections(team_id: str) -> list[IntegrationConnection]:
    with tenancy.as_tenant(None), session_scope() as s:  # platform lookup: which organization owns the workspace
        return list(s.exec(select(IntegrationConnection).where(IntegrationConnection.provider == "slack",
                                                               IntegrationConnection.owner_key == "org",
                                                               IntegrationConnection.account_id == team_id,
                                                               IntegrationConnection.status == "active")).all())


async def slack_actor(payload: dict[str, Any]) -> tuple[IntegrationConnection, User, str] | None:
    """(connection, Extensyv user, bot token) for the person who clicked, or None when they cannot be mapped."""
    team_id = (payload.get("team") or {}).get("id") or (payload.get("user") or {}).get("team_id")
    slack_user = (payload.get("user") or {}).get("id")
    if not team_id or not slack_user:
        return None
    for conn in slack_connections(team_id):
        token = await connections.access_token(conn.id)
        with tenancy.as_tenant(conn.org_id), session_scope() as s:
            link = s.exec(select(IntegrationLink).where(IntegrationLink.org_id == conn.org_id,
                                                        IntegrationLink.provider == "slack",
                                                        IntegrationLink.kind == "user",
                                                        IntegrationLink.external_id == slack_user)).first()
        email = await slack.user_email(token, slack_user)
        with tenancy.as_tenant(conn.org_id), session_scope() as s:
            user = _member_by_email(s, conn.org_id, email)
            if user is None or (link is not None and link.local_id != user.id):
                continue
            if link is None:
                put_link(s, conn.org_id, "slack", "user", user.id, slack_user, {"email": email})
        return conn, user, token
    return None


async def _slack_tell(token: str, payload: dict[str, Any], text: str) -> None:
    channel = (payload.get("channel") or {}).get("id") or (payload.get("container") or {}).get("channel_id")
    user = (payload.get("user") or {}).get("id")
    if channel and user:
        try:
            await slack.api("chat.postEphemeral", token, json={"channel": channel, "user": user, "text": text})
        except ProviderError as e:
            log.warning("slack ephemeral failed: %s", e)


async def handle_slack(rt: "Runtime", payload: dict[str, Any]) -> dict[str, Any] | None:
    """Handle one verified interaction. Returns a JSON body for Slack (modal errors) or None (empty 200)."""
    kind = payload.get("type")
    actor = await slack_actor(payload)
    if actor is None:
        if kind == "view_submission":
            return {"response_action": "errors", "errors": {"note": "Your Slack account is not linked to Extensyv."}}
        return None
    conn, user, token = actor
    if kind == "block_actions":
        action = (payload.get("actions") or [{}])[0]
        aid, value = action.get("action_id", ""), action.get("value", "")
        channel = (payload.get("container") or {}).get("channel_id") or (payload.get("channel") or {}).get("id")
        ts = (payload.get("container") or {}).get("message_ts") or (payload.get("message") or {}).get("ts")
        if aid.startswith("approve:"):
            card_id, _, option_id = value.partition("|")
            ok, msg, view = await respond_card(rt, conn.org_id, user.id, card_id, "approve", option_id)
            await _slack_after(token, payload, channel, ts, ok, msg, view)
        elif aid == "object":
            # the card id comes from the Slack payload: read it as the workspace's organization, never as platform
            with tenancy.as_tenant(conn.org_id), session_scope() as s:
                card = s.get(Card, value)
                title = (card.payload.get("title") if card else "") or "Decision"
            await slack.api("views.open", token, json={"trigger_id": payload.get("trigger_id"),
                                                       "view": slack.object_modal(value, channel, ts, title)})
        elif aid == "checkin_answer":
            state = ((payload.get("state") or {}).get("values") or {})
            answer = ((state.get("answer") or {}).get("value") or {}).get("value") or ""
            ok, msg = answer_checkin(conn.org_id, value, user.id, answer)
            if ok and channel and ts:
                with tenancy.as_tenant(conn.org_id), session_scope() as s:
                    link = get_link(s, conn.org_id, "slack", "message", f"checkin:{value}")
                question = (link.meta.get("question") if link else "") or ""
                await slack.api("chat.update", token, json={
                    "channel": channel, "ts": ts, "text": "Check-in answered",
                    "blocks": slack.checkin_blocks(value, question, checkin_link(), answered=answer)})
            else:
                await _slack_tell(token, payload, msg)
        return None
    if kind == "view_submission" and (payload.get("view") or {}).get("callback_id") == "extensyv_object":
        view_obj = payload["view"]
        card_id, channel, ts = (view_obj.get("private_metadata", "") + "||").split("|")[:3]
        values = (view_obj.get("state") or {}).get("values") or {}
        note = ((values.get("note") or {}).get("value") or {}).get("value") or ""
        ok, msg, view = await respond_card(rt, conn.org_id, user.id, card_id, "object", note=note)
        if not ok:
            return {"response_action": "errors", "errors": {"note": msg[:150]}}
        await _slack_after(token, payload, channel or None, ts or None, ok, msg, view)
        return None
    return None


async def _slack_after(token: str, payload: dict[str, Any], channel: str | None, ts: str | None, ok: bool, msg: str,
                       view: dict | None) -> None:
    if view and channel and ts:
        blocks = slack.result_blocks(view, card_link(view["id"]), msg) if ok else \
            slack.card_blocks(view, card_link(view["id"]))
        try:
            await slack.api("chat.update", token, json={"channel": channel, "ts": ts, "text": msg, "blocks": blocks})
        except ProviderError as e:
            log.warning("slack chat.update failed: %s", e)
    if not ok:
        await _slack_tell(token, payload, msg)


# ----------------------------------------------------------------------------------------------- Teams inbound
def teams_connections(tenant_id: str) -> list[IntegrationConnection]:
    with tenancy.as_tenant(None), session_scope() as s:
        return list(s.exec(select(IntegrationConnection).where(IntegrationConnection.provider == "teams",
                                                               IntegrationConnection.account_id == tenant_id,
                                                               IntegrationConnection.status == "active")).all())


def activity_tenant(activity: dict[str, Any]) -> str | None:
    return (((activity.get("channelData") or {}).get("tenant") or {}).get("id")
            or (activity.get("conversation") or {}).get("tenantId"))


async def handle_teams(rt: "Runtime", activity: dict[str, Any], claims: dict[str, Any]) -> dict[str, Any] | None:
    """One verified activity. Returns an invoke response body for Action.Execute, otherwise None."""
    tenant = activity_tenant(activity)
    conns = [c for c in teams_connections(tenant or "") if c.meta.get("app_id") == claims.get("aud")]
    is_invoke = activity.get("type") == "invoke"
    if not conns:
        return teams.invoke_message("Extensyv is not connected for this Microsoft 365 tenant.") if is_invoke else None
    conn = conns[0]
    frm, conv = activity.get("from") or {}, activity.get("conversation") or {}
    service_url = teams.check_service_url(activity.get("serviceUrl", ""))
    app_id, password, app_tenant = _teams_secret(conn)
    token = await teams.bot_token(app_id, password, app_tenant)
    user: User | None = None
    if frm.get("id") and conv.get("id") and frm.get("id") != f"28:{app_id}":
        try:
            member = await teams.get_member(token, service_url, conv["id"], frm["id"])
        except ProviderError as e:
            log.warning("teams roster lookup failed: %s", e)
            member = {}
        email = member.get("email") or member.get("userPrincipalName")
        with tenancy.as_tenant(conn.org_id), session_scope() as s:
            user = _member_by_email(s, conn.org_id, email)
            if user and conv.get("conversationType") == "personal":
                put_link(s, conn.org_id, "teams", "user", user.id, member.get("aadObjectId") or frm.get("aadObjectId")
                         or frm["id"], {"conversation_id": conv["id"], "service_url": service_url,
                                        "email": (email or "").lower()})
    if not is_invoke or activity.get("name") != "adaptiveCard/action":
        return None
    if user is None:
        return teams.invoke_message("Your Teams account is not linked to an Extensyv member of this organization.")
    action = (activity.get("value") or {}).get("action") or {}
    verb, data = action.get("verb"), action.get("data") or {}
    if verb in ("approve", "object"):
        card_id = str(data.get("card_id", ""))
        ok, msg, view = await respond_card(rt, conn.org_id, user.id, card_id, verb, data.get("option_id"),
                                           data.get("note"))
        if view is None:
            return teams.invoke_message(msg)
        card = teams.card_adaptive(view, card_link(card_id), outcome=msg if ok else None)
        if not ok:
            card["body"].insert(0, {"type": "TextBlock", "text": msg, "wrap": True, "color": "Attention"})
        return teams.invoke_card(card)
    if verb == "checkin_answer":
        checkin_id, answer = str(data.get("checkin_id", "")), str(data.get("answer", ""))
        ok, msg = answer_checkin(conn.org_id, checkin_id, user.id, answer)
        if not ok:
            return teams.invoke_message(msg)
        with tenancy.as_tenant(conn.org_id), session_scope() as s:
            link = get_link(s, conn.org_id, "teams", "message", f"checkin:{checkin_id}")
        question = (link.meta.get("question") if link else "") or ""
        return teams.invoke_card(teams.checkin_adaptive(checkin_id, question, checkin_link(), answered=answer))
    return teams.invoke_message("Unknown action.")
