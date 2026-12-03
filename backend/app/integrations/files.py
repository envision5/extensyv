"""Files: Google Drive v3 and SharePoint / OneDrive (Microsoft Graph), searched and downloaded with the person's own
token, so only files they can open are listed or imported. Imports go through services.knowledge.ingest().

Google Docs editors files are exported (Docs and Slides as text/plain or PDF, Sheets as CSV, others as PDF).
Microsoft file ids are "<drive id>!<item id>" so SharePoint document libraries and OneDrive share one id space.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from sqlmodel import Session

from ..config import get_settings
from . import connections
from .http import NotConnected, ProviderError, call

log = logging.getLogger("extensyv.integrations")
GOOGLE_EXPORT = {"application/vnd.google-apps.document": "text/plain",
                 "application/vnd.google-apps.presentation": "text/plain",
                 "application/vnd.google-apps.spreadsheet": "text/csv"}
EXT = {"text/plain": ".txt", "text/csv": ".csv", "application/pdf": ".pdf"}
_ID = re.compile(r"^[A-Za-z0-9_\-!.]{1,300}$")


@dataclass
class Download:
    file_id: str
    name: str
    mime: str
    content: bytes
    web_url: str | None
    source: str  # knowledge DOCUMENT_SOURCES: google_drive | sharepoint | onedrive


def _limit() -> int:
    return get_settings().integrations_max_file_bytes


def _google_item(f: dict[str, Any]) -> dict[str, Any]:
    return {"provider": "google", "file_id": f["id"], "name": f.get("name"), "mime": f.get("mimeType"),
            "size": int(f["size"]) if f.get("size") else None, "modified_at": f.get("modifiedTime"),
            "web_url": f.get("webViewLink"), "owner": ((f.get("owners") or [{}])[0]).get("emailAddress"),
            "folder": f.get("mimeType") == "application/vnd.google-apps.folder"}


def _graph_item(f: dict[str, Any]) -> dict[str, Any]:
    drive_id = (f.get("parentReference") or {}).get("driveId") or ""
    return {"provider": "microsoft", "file_id": f"{drive_id}!{f['id']}", "name": f.get("name"),
            "mime": (f.get("file") or {}).get("mimeType"), "size": f.get("size"),
            "modified_at": f.get("lastModifiedDateTime"), "web_url": f.get("webUrl"),
            "owner": ((f.get("createdBy") or {}).get("user") or {}).get("email"), "folder": "folder" in f}


async def search(conn_id: str, provider: str, q: str | None, *, site_id: str | None = None,
                 drive_id: str | None = None, limit: int = 25) -> list[dict[str, Any]]:
    st = get_settings()
    token = await connections.access_token(conn_id)
    q = (q or "").strip()[:200]
    if provider == "google":
        expr = "trashed = false"
        if q:
            safe = q.replace("\\", "\\\\").replace("'", "\\'")
            expr += f" and (name contains '{safe}' or fullText contains '{safe}')"
        params: dict[str, Any] = {
            "q": expr, "pageSize": limit, "supportsAllDrives": "true", "includeItemsFromAllDrives": "true",
            "corpora": "allDrives",
            "fields": "files(id,name,mimeType,size,modifiedTime,webViewLink,owners(emailAddress))"}
        if not q:
            params["orderBy"] = "modifiedTime desc"
        body = await call("google", "GET", f"{st.google_api_url}/drive/v3/files", token=token, params=params)
        return [_google_item(f) for f in body.get("files", [])]
    for v in (site_id, drive_id):
        if v and not _ID.match(v.replace(",", "")):
            raise ProviderError("microsoft", "invalid site or drive id", 400)
    if drive_id:
        root = f"{st.microsoft_graph_url}/drives/{drive_id}/root"
    elif site_id:
        root = f"{st.microsoft_graph_url}/sites/{site_id}/drive/root"
    else:
        root = f"{st.microsoft_graph_url}/me/drive/root"
    if q:
        url = f"{root}/search(q='{quote(q.replace(chr(39), chr(39) * 2))}')"
    else:
        url = f"{root}/children"
    body = await call("microsoft", "GET", url, token=token, params={"$top": limit})
    return [_graph_item(f) for f in body.get("value", [])][:limit]


async def sources(conn_id: str) -> list[dict[str, Any]]:
    """SharePoint sites and drives the person can reach (to pick a document library)."""
    st = get_settings()
    token = await connections.access_token(conn_id)
    drives = await call("microsoft", "GET", f"{st.microsoft_graph_url}/me/drives", token=token)
    sites = await call("microsoft", "GET", f"{st.microsoft_graph_url}/sites", token=token, params={"search": "*"})
    return ([{"kind": "drive", "id": d["id"], "name": d.get("name"), "web_url": d.get("webUrl")}
             for d in drives.get("value", [])]
            + [{"kind": "site", "id": x["id"], "name": x.get("displayName") or x.get("name"), "web_url": x.get("webUrl")}
               for x in sites.get("value", [])])


async def download(conn_id: str, provider: str, file_id: str, export_as: str = "text/plain") -> Download:
    st = get_settings()
    if not _ID.match(file_id):
        raise ProviderError(provider, "invalid file id", 400)
    token = await connections.access_token(conn_id)
    if provider == "google":
        base = f"{st.google_api_url}/drive/v3/files/{file_id}"
        meta = await call("google", "GET", base, token=token,
                          params={"fields": "id,name,mimeType,size,webViewLink", "supportsAllDrives": "true"})
        mime = meta.get("mimeType", "")
        if mime == "application/vnd.google-apps.folder":
            raise ProviderError("google", "folders cannot be imported", 400)
        if mime.startswith("application/vnd.google-apps."):
            target = GOOGLE_EXPORT.get(mime, "application/pdf")
            if export_as == "application/pdf" and mime != "application/vnd.google-apps.spreadsheet":
                target = "application/pdf"
            r = await call("google", "GET", f"{base}/export", token=token, params={"mimeType": target}, raw=True)
            name = meta.get("name", file_id)
            name += "" if name.lower().endswith(EXT[target]) else EXT[target]
            content, mime = r.content, target
        else:
            if meta.get("size") and int(meta["size"]) > _limit():
                raise ProviderError("google", "file is too large to import", 413)
            r = await call("google", "GET", base, token=token, params={"alt": "media", "supportsAllDrives": "true"},
                           raw=True)
            content, name = r.content, meta.get("name", file_id)
        web, source = meta.get("webViewLink"), "google_drive"
    else:
        drive_id, _, item_id = file_id.partition("!")
        if not drive_id or not item_id:
            raise ProviderError("microsoft", "invalid file id", 400)
        base = f"{st.microsoft_graph_url}/drives/{drive_id}/items/{item_id}"
        meta = await call("microsoft", "GET", base, token=token)
        if "folder" in meta:
            raise ProviderError("microsoft", "folders cannot be imported", 400)
        if (meta.get("size") or 0) > _limit():
            raise ProviderError("microsoft", "file is too large to import", 413)
        # /content answers 302 to a short-lived pre-authenticated URL; httpx drops Authorization on that redirect
        r = await call("microsoft", "GET", f"{base}/content", token=token, raw=True, follow_redirects=True)
        content, name = r.content, meta.get("name", item_id)
        mime, web = (meta.get("file") or {}).get("mimeType") or "application/octet-stream", meta.get("webUrl")
        drive_type = (meta.get("parentReference") or {}).get("driveType")
        source = "sharepoint" if drive_type == "documentLibrary" else "onedrive"
    if len(content) > _limit():
        raise ProviderError(provider, "file is too large to import", 413)
    return Download(file_id, name[:250], mime, content, web, source)


async def import_files(s: Session, *, org_id: str, user_id: str, provider: str, file_ids: list[str], extensyv_id: str,
                       visibility: str, export_as: str = "text/plain") -> list[dict[str, Any]]:
    """Download each file with the person's token and hand it to the knowledge service."""
    conn = connections.active(s, org_id, provider, user_id)
    if conn is None:
        raise NotConnected(f"Connect your {provider} account first")
    try:
        from ..services import knowledge  # built by the knowledge workstream
        ingest = knowledge.ingest
    except (ImportError, AttributeError):
        knowledge = None
        ingest = None
    results = []
    for fid in file_ids:
        if ingest is None:
            results.append({"file_id": fid, "status": "skipped", "error": "document import is not available"})
            continue
        try:
            d = await download(conn.id, provider, fid, export_as)
            doc = ingest(s, org_id=org_id, extensyv_id=extensyv_id, owner_id=user_id, filename=d.name, content=d.content,
                         mime=d.mime, source=d.source,
                         source_ref=d.web_url or fid, visibility=visibility)
            results.append({"file_id": fid, "status": "imported", "name": d.name, "mime": d.mime,
                            "document_id": getattr(doc, "id", None) or (doc.get("id") if isinstance(doc, dict) else None)})
        except ProviderError as e:
            results.append({"file_id": fid, "status": "failed", "error": str(e)[:300]})
        except NotConnected as e:
            results.append({"file_id": fid, "status": "failed", "error": str(e)})
        except Exception as e:  # noqa: BLE001 - ingest validation (type, size, visibility) is the knowledge service's
            s.rollback()
            msg = getattr(e, "message", None) or str(e)
            results.append({"file_id": fid, "status": "failed", "error": msg[:300]})
    return results
