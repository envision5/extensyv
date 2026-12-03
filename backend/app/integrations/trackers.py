"""Issue trackers: Jira Cloud (REST v3), Linear (GraphQL) and Asana (REST). Create or update one task per action
item, and map statuses in both directions.

Extensyv statuses: open | in_progress | done | cancelled.
  Jira:   status category new / indeterminate / done (a "cancel"/"won't do" status name means cancelled)
  Linear: workflow state type backlog, triage, unstarted / started / completed / canceled
  Asana:  completed false / true (Asana has no in-progress or cancelled state)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ..config import get_settings
from .http import ProviderError, call

JIRA_CATEGORY = {"open": "new", "in_progress": "indeterminate", "done": "done", "cancelled": "done"}
LINEAR_TYPE = {"open": "unstarted", "in_progress": "started", "done": "completed", "cancelled": "canceled"}
CANCEL_WORDS = ("cancel", "won't", "wont", "declined", "rejected", "obsolete")


@dataclass
class TaskFields:
    title: str
    detail: str
    status: str
    extensyv_url: str
    assignee_email: str | None = None
    due_date: str | None = None  # YYYY-MM-DD


@dataclass
class Synced:
    external_id: str
    url: str | None


# ----------------------------------------------------------------------------------------------- inbound mapping
def from_jira(status: dict[str, Any]) -> str | None:
    name = (status.get("name") or "").lower()
    cat = ((status.get("statusCategory") or {}).get("key") or "").lower()
    if cat == "done":
        return "cancelled" if any(w in name for w in CANCEL_WORDS) else "done"
    return {"new": "open", "indeterminate": "in_progress"}.get(cat)


def from_linear(state_type: str | None) -> str | None:
    return {"backlog": "open", "triage": "open", "unstarted": "open", "started": "in_progress",
            "completed": "done", "canceled": "cancelled"}.get((state_type or "").lower())


def from_asana(completed: bool, current: str) -> str | None:
    """Asana only knows completed or not: keep Extensyv's finer status unless the two disagree."""
    if completed and current not in ("done", "cancelled"):
        return "done"
    if not completed and current in ("done", "cancelled"):
        return "open"
    return None


# ----------------------------------------------------------------------------------------------- Jira
def _jira_base(cloud_id: str) -> str:
    return f"{get_settings().jira_api_url}/ex/jira/{cloud_id}/rest/api/3"


def _adf(text: str, link: str) -> dict[str, Any]:
    content: list[dict[str, Any]] = [{"type": "paragraph", "content": [{"type": "text", "text": line}]}
                                     for line in text.splitlines() if line.strip()]
    content.append({"type": "paragraph", "content": [{"type": "text", "text": "Open in Extensyv",
                                                      "marks": [{"type": "link", "attrs": {"href": link}}]}]})
    return {"type": "doc", "version": 1, "content": content}


async def jira_sync(token: str, cloud_id: str, site_url: str | None, target: dict[str, Any], f: TaskFields,
                    external_id: str | None) -> Synced:
    base = _jira_base(cloud_id)
    fields: dict[str, Any] = {"summary": f.title[:255], "description": _adf(f.detail, f.extensyv_url),
                              "duedate": f.due_date}
    if f.assignee_email:
        users = await call("jira", "GET", f"{base}/user/search", token=token, params={"query": f.assignee_email})
        match = next((u for u in users or [] if (u.get("emailAddress") or "").lower() == f.assignee_email), None)
        match = match or (users[0] if users and len(users) == 1 else None)
        if match:
            fields["assignee"] = {"accountId": match["accountId"]}
    if external_id:
        await call("jira", "PUT", f"{base}/issue/{external_id}", token=token, json={"fields": fields})
        issue = await call("jira", "GET", f"{base}/issue/{external_id}", token=token, params={"fields": "status"})
        issue_id, key = external_id, issue.get("key", external_id)
        current = from_jira((issue.get("fields") or {}).get("status") or {})
    else:
        fields["project"] = {"key": target["project_key"]}
        fields["issuetype"] = {"name": target.get("issue_type") or "Task"}
        created = await call("jira", "POST", f"{base}/issue", token=token, json={"fields": fields})
        issue_id, key, current = created["id"], created["key"], "open"
    if current != f.status:
        await _jira_transition(token, base, issue_id, f.status)
    return Synced(str(issue_id), f"{site_url.rstrip('/')}/browse/{key}" if site_url else None)


async def _jira_transition(token: str, base: str, issue_id: str, status: str) -> None:
    body = await call("jira", "GET", f"{base}/issue/{issue_id}/transitions", token=token)
    want = JIRA_CATEGORY[status]
    options = [t for t in body.get("transitions", [])
               if ((t.get("to") or {}).get("statusCategory") or {}).get("key") == want]
    if status in ("done", "cancelled"):
        cancel = [t for t in options if any(w in (t.get("name") or "").lower() for w in CANCEL_WORDS)]
        rest = [t for t in options if t not in cancel]
        options = (cancel + rest) if status == "cancelled" else (rest + cancel)
    if options:
        await call("jira", "POST", f"{base}/issue/{issue_id}/transitions", token=token,
                   json={"transition": {"id": options[0]["id"]}})


# ----------------------------------------------------------------------------------------------- Linear
async def _gql(token: str, query: str, variables: dict[str, Any]) -> dict[str, Any]:
    body = await call("linear", "POST", f"{get_settings().linear_api_url}/graphql", token=token,
                      json={"query": query, "variables": variables})
    if body.get("errors"):
        raise ProviderError("linear", str(body["errors"][0].get("message", "GraphQL error"))[:300], 400)
    return body.get("data") or {}


LINEAR_STATES = "query($team: String!) { team(id: $team) { states { nodes { id type name } } } }"
LINEAR_USER = "query($email: String!) { users(filter: { email: { eq: $email } }) { nodes { id } } }"
LINEAR_CREATE = ("mutation($input: IssueCreateInput!) { issueCreate(input: $input) "
                 "{ success issue { id identifier url } } }")
LINEAR_UPDATE = ("mutation($id: String!, $input: IssueUpdateInput!) { issueUpdate(id: $id, input: $input) "
                 "{ success issue { id identifier url } } }")


async def linear_sync(token: str, target: dict[str, Any], f: TaskFields, external_id: str | None) -> Synced:
    team = target["team_id"]
    states = (await _gql(token, LINEAR_STATES, {"team": team})).get("team", {}).get("states", {}).get("nodes", [])
    state = next((x for x in states if x.get("type") == LINEAR_TYPE[f.status]), None)
    data: dict[str, Any] = {"title": f.title[:255],
                            "description": f"{f.detail}\n\n[Open in Extensyv]({f.extensyv_url})".strip(),
                            "dueDate": f.due_date}
    if state:
        data["stateId"] = state["id"]
    if f.assignee_email:
        users = (await _gql(token, LINEAR_USER, {"email": f.assignee_email})).get("users", {}).get("nodes", [])
        if users:
            data["assigneeId"] = users[0]["id"]
    if external_id:
        out = (await _gql(token, LINEAR_UPDATE, {"id": external_id, "input": data})).get("issueUpdate") or {}
    else:
        out = (await _gql(token, LINEAR_CREATE, {"input": {**data, "teamId": team}})).get("issueCreate") or {}
    if not out.get("success"):
        raise ProviderError("linear", "issue was not saved", 400)
    issue = out["issue"]
    return Synced(issue["id"], issue.get("url"))


# ----------------------------------------------------------------------------------------------- Asana
async def asana_sync(token: str, target: dict[str, Any], f: TaskFields, external_id: str | None) -> Synced:
    base = get_settings().asana_api_url
    data: dict[str, Any] = {"name": f.title[:255], "notes": f"{f.detail}\n\nOpen in Extensyv: {f.extensyv_url}".strip(),
                            "due_on": f.due_date, "completed": f.status in ("done", "cancelled")}
    if f.assignee_email:
        data["assignee"] = f.assignee_email  # Asana accepts a user gid or e-mail address
    params = {"opt_fields": "gid,permalink_url,completed"}

    async def send(d: dict[str, Any]) -> dict[str, Any]:
        if external_id:
            return await call("asana", "PUT", f"{base}/tasks/{external_id}", token=token, json={"data": d},
                              params=params)
        return await call("asana", "POST", f"{base}/tasks", token=token,
                          json={"data": {**d, "projects": [target["project_gid"]]}}, params=params)
    try:
        body = await send(data)
    except ProviderError as e:
        if e.status != 400 or "assignee" not in data:
            raise
        body = await send({k: v for k, v in data.items() if k != "assignee"})  # not a member of the workspace
    task = body.get("data") or {}
    return Synced(task["gid"], task.get("permalink_url"))


async def asana_task(token: str, gid: str) -> dict[str, Any]:
    body = await call("asana", "GET", f"{get_settings().asana_api_url}/tasks/{gid}", token=token,
                      params={"opt_fields": "gid,completed,name"})
    return body.get("data") or {}


async def asana_register_webhook(token: str, project_gid: str, target_url: str) -> str:
    """Asana calls `target_url` with X-Hook-Secret during this request (the handshake) before answering."""
    body = await call("asana", "POST", f"{get_settings().asana_api_url}/webhooks", token=token,
                      json={"data": {"resource": project_gid, "target": target_url,
                                     "filters": [{"resource_type": "task", "action": "changed",
                                                  "fields": ["completed"]}]}})
    return (body.get("data") or {}).get("gid", "")
