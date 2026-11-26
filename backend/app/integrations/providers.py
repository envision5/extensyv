"""OAuth 2.0 details of each provider: endpoints, scopes, how tokens are exchanged, revoked and described.
Every base URL comes from settings so tests (and sovereign-cloud deployments) can point elsewhere."""
from __future__ import annotations

import base64
from dataclasses import dataclass, field
from typing import Any

from ..config import Settings, get_settings
from .http import ProviderError, call

TRACKERS = ("jira", "linear", "asana")
CALENDARS = ("google", "microsoft")
FILES = ("google", "microsoft")
CHATS = ("slack", "teams")
PROVIDERS = ("jira", "linear", "asana", "google", "microsoft", "slack", "teams")
PERSONAL = ("google", "microsoft")  # people connect these for their own calendar and files
LABELS = {"jira": "Jira", "linear": "Linear", "asana": "Asana", "google": "Google Workspace",
          "microsoft": "Microsoft 365", "slack": "Slack", "teams": "Microsoft Teams"}
KINDS = {"jira": ["tracker"], "linear": ["tracker"], "asana": ["tracker"], "google": ["calendar", "files"],
         "microsoft": ["calendar", "files"], "slack": ["chat"], "teams": ["chat"]}


def redirect_uri(provider: str) -> str:
    return f"{get_settings().public_url.rstrip('/')}/integrations/callback/{provider}"


def scopes(provider: str, st: Settings | None = None) -> list[str]:
    """Configured scopes as a list (settings may separate them with spaces or commas)."""
    raw = getattr(st or get_settings(), f"{provider}_scopes", "")
    return [x for x in raw.replace(",", " ").split() if x]


def configured(provider: str, st: Settings | None = None) -> bool:
    st = st or get_settings()
    if provider == "teams":
        return bool(st.teams_app_id and st.teams_app_password)
    ok = bool(getattr(st, f"{provider}_client_id", "") and getattr(st, f"{provider}_client_secret", ""))
    return ok and (provider != "slack" or bool(st.slack_signing_secret))


@dataclass
class Tokens:
    access_token: str
    refresh_token: str | None = None
    expires_in: int | None = None
    scopes: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass
class Account:
    account_id: str | None
    label: str
    meta: dict[str, Any] = field(default_factory=dict)


# ----------------------------------------------------------------------------------------------- authorize
PKCE = {"linear", "asana", "google", "microsoft"}  # Atlassian 3LO and Slack v2 do not take a code_challenge


def mail_scopes(provider: str, st: Settings | None = None) -> list[str]:
    """The read-only mail scopes for a provider that has them (Google, Microsoft), else an empty list."""
    raw = getattr(st or get_settings(), f"{provider}_mail_scopes", "") if provider in ("google", "microsoft") else ""
    return [x for x in raw.replace(",", " ").split() if x]
def authorize_url(provider: str, *, state: str, challenge: str, login_hint: str | None = None,
                  extra_scopes: list[str] | None = None) -> str:
    from urllib.parse import urlencode
    st = get_settings()
    q: dict[str, str] = {"client_id": getattr(st, f"{provider}_client_id"), "redirect_uri": redirect_uri(provider),
                         "response_type": "code", "state": state}
    sc = scopes(provider, st) + [x for x in (extra_scopes or []) if x not in scopes(provider, st)]
    if provider == "jira":
        base = f"{st.jira_auth_url}/authorize"
        q.update(audience="api.atlassian.com", scope=" ".join(sc), prompt="consent")
    elif provider == "linear":
        base = f"{st.linear_auth_url}/oauth/authorize"
        q.update(scope=",".join(sc), prompt="consent")
    elif provider == "asana":
        base = f"{st.asana_auth_url}/-/oauth_authorize"
        q.update(scope=" ".join(sc))
    elif provider == "google":
        base = f"{st.google_auth_url}/o/oauth2/v2/auth"
        q.update(scope=" ".join(sc), access_type="offline", prompt="consent", include_granted_scopes="true")
    elif provider == "microsoft":
        base = f"{st.microsoft_login_url}/{st.microsoft_tenant}/oauth2/v2.0/authorize"
        q.update(scope=" ".join(sc), response_mode="query", prompt="select_account")
    elif provider == "slack":
        base = f"{st.slack_auth_url}/oauth/v2/authorize"
        q.update(scope=",".join(sc), user_scope="")
    else:
        raise ValueError(provider)
    if provider in PKCE:
        q.update(code_challenge=challenge, code_challenge_method="S256")
    if login_hint and provider in ("google", "microsoft"):
        q["login_hint"] = login_hint
    return f"{base}?{urlencode(q)}"


# ----------------------------------------------------------------------------------------------- tokens
def _token_endpoint(provider: str, st: Settings) -> str:
    return {"jira": f"{st.jira_auth_url}/oauth/token", "linear": f"{st.linear_api_url}/oauth/token",
            "asana": f"{st.asana_auth_url}/-/oauth_token", "google": f"{st.google_token_url}/token",
            "microsoft": f"{st.microsoft_login_url}/{st.microsoft_tenant}/oauth2/v2.0/token",
            "slack": f"{st.slack_api_url}/oauth.v2.access"}[provider]


def _parse(provider: str, body: dict[str, Any]) -> Tokens:
    if provider == "slack" and not body.get("ok"):
        raise ProviderError("slack", str(body.get("error", "oauth failed")), 400)
    if not body.get("access_token"):
        raise ProviderError(provider, "token response has no access_token", 400)
    raw_scope = body.get("scope") or ""
    sc = [x for x in raw_scope.replace(",", " ").split() if x]
    extra = {k: v for k, v in body.items() if k not in ("access_token", "refresh_token", "id_token", "expires_in",
                                                         "scope", "token_type", "ok")}
    return Tokens(access_token=body["access_token"], refresh_token=body.get("refresh_token"),
                  expires_in=int(body["expires_in"]) if body.get("expires_in") else None, scopes=sc, extra=extra)


async def _token_request(provider: str, form: dict[str, str]) -> Tokens:
    st = get_settings()
    client_id, secret = getattr(st, f"{provider}_client_id"), getattr(st, f"{provider}_client_secret")
    headers: dict[str, str] = {}
    if provider == "jira":
        body = await call(provider, "POST", _token_endpoint(provider, st),
                          json={**form, "client_id": client_id, "client_secret": secret})
        return _parse(provider, body)
    if provider == "slack":  # Slack prefers HTTP Basic client authentication
        headers["Authorization"] = "Basic " + base64.b64encode(f"{client_id}:{secret}".encode()).decode()
    else:
        form = {**form, "client_id": client_id, "client_secret": secret}
    if provider == "microsoft":
        form["scope"] = " ".join(scopes(provider, st))
    body = await call(provider, "POST", _token_endpoint(provider, st), data=form, headers=headers)
    return _parse(provider, body)


async def exchange(provider: str, code: str, verifier: str) -> Tokens:
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": redirect_uri(provider)}
    if provider in PKCE:
        form["code_verifier"] = verifier
    return await _token_request(provider, form)


async def refresh(provider: str, refresh_token: str) -> Tokens:
    return await _token_request(provider, {"grant_type": "refresh_token", "refresh_token": refresh_token})


async def revoke(provider: str, access_token: str | None, refresh_token: str | None) -> None:
    """Best effort: tell the provider to drop the grant. Jira and Microsoft have no per-grant revocation."""
    st = get_settings()
    if provider == "google":
        await call(provider, "POST", f"{st.google_token_url}/revoke", data={"token": refresh_token or access_token})
    elif provider == "linear" and access_token:
        await call(provider, "POST", f"{st.linear_api_url}/oauth/revoke", token=access_token)
    elif provider == "asana" and (refresh_token or access_token):
        await call(provider, "POST", f"{st.asana_auth_url}/-/oauth_revoke",
                   data={"client_id": st.asana_client_id, "client_secret": st.asana_client_secret,
                         "token": refresh_token or access_token})
    elif provider == "slack" and access_token:
        await call(provider, "POST", f"{st.slack_api_url}/auth.revoke", token=access_token)


# ----------------------------------------------------------------------------------------------- account
async def account(provider: str, tokens: Tokens) -> Account:
    """Who or what was connected: shown to admins, and used to route inbound events to the organization."""
    st = get_settings()
    t = tokens.access_token
    if provider == "jira":
        sites = await call(provider, "GET", f"{st.jira_api_url}/oauth/token/accessible-resources", token=t)
        if not sites:
            raise ProviderError(provider, "the account has no accessible Jira site", 400)
        site = next((x for x in sites if "write:jira-work" in x.get("scopes", [])), sites[0])
        return Account(site["id"], site.get("name") or site.get("url", ""), {"site_url": site.get("url")})
    if provider == "linear":
        body = await call(provider, "POST", f"{st.linear_api_url}/graphql", token=t,
                          json={"query": "{ viewer { id name email } organization { id name urlKey } }"})
        d = body.get("data") or {}
        org, viewer = d.get("organization") or {}, d.get("viewer") or {}
        return Account(org.get("id"), org.get("name", ""), {"url_key": org.get("urlKey"),
                                                            "viewer": viewer.get("email")})
    if provider == "asana":
        me = (await call(provider, "GET", f"{st.asana_api_url}/users/me", token=t)).get("data", {})
        ws = me.get("workspaces") or []
        return Account(me.get("gid"), me.get("email") or me.get("name", ""),
                       {"workspaces": [{"gid": w.get("gid"), "name": w.get("name")} for w in ws][:20]})
    if provider == "google":
        me = await call(provider, "GET", f"{st.google_api_url}/oauth2/v3/userinfo", token=t)
        if not me.get("email_verified", False):
            raise ProviderError(provider, "the Google account e-mail is not verified", 400)
        return Account(me.get("sub"), me.get("email", ""), {"email": (me.get("email") or "").lower(),
                                                            "hd": me.get("hd")})
    if provider == "microsoft":
        me = await call(provider, "GET", f"{st.microsoft_graph_url}/me", token=t,
                        params={"$select": "id,displayName,mail,userPrincipalName"})
        email = (me.get("mail") or me.get("userPrincipalName") or "").lower()
        return Account(me.get("id"), email or me.get("displayName", ""), {"email": email})
    if provider == "slack":
        team = tokens.extra.get("team") or {}
        return Account(team.get("id"), team.get("name", ""), {"bot_user_id": tokens.extra.get("bot_user_id"),
                                                              "app_id": tokens.extra.get("app_id")})
    raise ValueError(provider)
