"""Company knowledge for advocate agents and their people.
Documents: uploaded (or imported by app/integrations through `ingest`) into an Extensyv or the organization library.
The original file is stored encrypted (AES-256-GCM, one random data key per document, wrapped by the keyring);
the extracted text is stored as overlapping chunks and searched with BM25 (pure Python, in-memory index per
organization, rebuilt when the organization's documents change). Visibility: private (owner), extensyv
(participants of that Extensyv), org (active members). Every read goes through `can_see`.
Check-ins: an agent asks its own principal a question its mandate does not cover (`create_checkin`), waits a
little for the answer (`wait_for_answer`), otherwise proceeds with its default. Answers that arrive after the
wait are posted into the decision as the person's directive (`deliver_late_answers`). `expire_checkins` and
`deliver_late_answers` are meant to be called by the scheduler.
"""
from __future__ import annotations
import asyncio
import csv
import hashlib
import io
import json
import logging
import math
import os
import re
import threading
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from html.parser import HTMLParser
from pathlib import Path
from collections.abc import Callable
from typing import Any
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import delete, func, update
from sqlmodel import Session, select
from .. import crypto, tenancy
from ..config import get_settings
from ..db import session_scope
from ..events import hub
from ..models import CheckIn, Decision, Document, DocumentChunk, Mandate, Extensyv, User
from ..models.knowledge import DOCUMENT_SOURCES, DOCUMENT_VISIBILITY
from ..util import iso, to_utc, utcnow
from . import audit, hooks, ledger, notify, webhooks
from .errors import Conflict, Forbidden, Invalid, NotFound, TooMany
log = logging.getLogger("extensyv.knowledge")
CHUNK_CHARS = 1200
CHUNK_OVERLAP = 200
MAX_TEXT_CHARS = 5_000_000
MAX_UNZIPPED_BYTES = 300_000_000  # docx/xlsx are zip files: refuse zip bombs
PREVIEW_CHARS = 2000
def _settings():  # noqa: ANN202
    """The running app's settings (tests build their own), else the process settings."""
    from ..runtime import get_runtime
    try:
        return get_runtime().settings
    except RuntimeError:
        return get_settings()
# ============================================================================================ type detection
KIND_BY_EXT = {".txt": "txt", ".text": "txt", ".log": "txt", ".md": "md", ".markdown": "md", ".csv": "csv",
               ".json": "json", ".html": "html", ".htm": "html", ".pdf": "pdf", ".docx": "docx", ".xlsx": "xlsx"}
MIME_BY_KIND = {"txt": "text/plain", "md": "text/markdown", "csv": "text/csv", "json": "application/json",
                "html": "text/html", "pdf": "application/pdf",
                "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"}
KIND_BY_MIME = {v: k for k, v in MIME_BY_KIND.items()} | {"text/x-markdown": "md", "text/html; charset=utf-8": "html"}
TEXT_KINDS = {"txt", "md", "csv", "json", "html"}
BLOCKED_EXT = {".exe", ".dll", ".so", ".dylib", ".bat", ".cmd", ".com", ".scr", ".msi", ".ps1", ".psm1", ".vbs",
               ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta", ".sh", ".bash", ".jar", ".apk", ".app", ".bin",
               ".elf", ".deb", ".rpm", ".cpl", ".pif", ".lnk", ".reg", ".docm", ".xlsm", ".pptm", ".iso", ".dmg"}
EXEC_MAGIC = (b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xfe\xed\xfa\xce", b"\xfe\xed\xfa\xcf",
              b"\xca\xfe\xba\xbe", b"#!")
def _is_executable(content: bytes) -> bool:
    head = content[:1024]
    if head.startswith(EXEC_MAGIC):
        return True
    return head.startswith(b"MZ") and b"\x00" in head  # PE/DOS executables (a text file never has NUL bytes)
def _zip_kind(content: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            infos = z.infolist()
            if sum(i.file_size for i in infos) > MAX_UNZIPPED_BYTES:
                raise Invalid("The archive expands to more than we accept")
            names = {i.filename for i in infos}
    except zipfile.BadZipFile as e:
        raise Invalid("Corrupt Office file") from e
    if any(n.lower().endswith("vbaproject.bin") for n in names):
        raise Invalid("Files with macros are not accepted")
    if "word/document.xml" in names:
        return "docx"
    if "xl/workbook.xml" in names:
        return "xlsx"
    raise Invalid("Unsupported archive type")
def detect(filename: str, content: bytes, mime: str | None = None) -> tuple[str, str]:
    """(kind, mime) from the extension and the file's magic bytes; refuses executables and mismatches."""
    ext = Path(filename).suffix.lower()
    if ext in BLOCKED_EXT or _is_executable(content):
        raise Invalid("Executable files are not accepted")
    magic = "pdf" if content.startswith(b"%PDF-") else _zip_kind(content) if content.startswith(b"PK\x03\x04") \
        else None
    claimed = KIND_BY_EXT.get(ext) or KIND_BY_MIME.get((mime or "").split(";")[0].strip().lower())
    if magic:
        if claimed and claimed != magic:
            raise Invalid(f"The file's content ({magic}) does not match its name ({ext or mime})")
        return magic, MIME_BY_KIND[magic]
    if claimed in ("pdf", "docx", "xlsx"):
        raise Invalid(f"The file's content does not match its name ({ext or mime})")
    if b"\x00" in content[:8192] and not content.startswith((b"\xff\xfe", b"\xfe\xff")):
        raise Invalid("Unsupported binary file; accepted: txt, md, csv, json, html, pdf, docx, xlsx")
    if claimed is None and ext:
        raise Invalid(f"Unsupported file type {ext}; accepted: txt, md, csv, json, html, pdf, docx, xlsx")
    kind = claimed or "txt"
    return kind, MIME_BY_KIND[kind]
# ============================================================================================ extraction
def _decode(content: bytes) -> str:
    if content.startswith((b"\xff\xfe", b"\xfe\xff")):
        return content.decode("utf-16")
    try:
        return content.decode("utf-8-sig")
    except UnicodeDecodeError:
        return content.decode("cp1252", errors="replace")
class _HTMLText(HTMLParser):
    SKIP = {"script", "style", "noscript", "template", "head"}
    BLOCK = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "section", "article", "table",
             "ul", "ol", "pre", "blockquote", "title"}
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0
    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        if tag in self.SKIP:
            self.skip += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")
        elif tag in ("td", "th"):
            self.parts.append(" | ")
    def handle_endtag(self, tag: str) -> None:
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n")
    def handle_data(self, data: str) -> None:
        if not self.skip:
            self.parts.append(data)
def _html(text: str) -> str:
    p = _HTMLText()
    p.feed(text)
    p.close()
    return "".join(p.parts)
def _flatten(value: Any, path: str = "") -> list[str]:
    if isinstance(value, dict):
        return [line for k, v in value.items() for line in _flatten(v, f"{path}.{k}" if path else str(k))]
    if isinstance(value, list):
        return [line for i, v in enumerate(value) for line in _flatten(v, f"{path}[{i}]")]
    return [f"{path}: {value}" if path else str(value)]
def _rows_text(rows, header: list[str] | None = None, label: str = "Row") -> list[str]:  # noqa: ANN001
    lines = []
    for i, row in enumerate(rows, 1):
        cells = ["" if v is None else str(v).strip() for v in row]
        if not any(cells):
            continue
        if header and i > 1:
            cells = [f"{header[j]}: {c}" if j < len(header) and header[j] else c for j, c in enumerate(cells) if c]
        else:
            cells = [c for c in cells if c]
        lines.append(f"{label} {i}: " + " | ".join(cells))
    return lines
def _pdf(content: bytes) -> str:
    from pypdf import PdfReader
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted and not reader.decrypt(""):
            raise Invalid("Password-protected PDFs are not accepted")
        return "\n\n".join(f"[Page {i}]\n{(p.extract_text() or '').strip()}" for i, p in enumerate(reader.pages, 1))
    except Invalid:
        raise
    except Exception as e:  # noqa: BLE001 - malformed PDF
        raise Invalid("Could not read this PDF") from e
def _docx(content: bytes) -> str:
    import docx
    try:
        d = docx.Document(io.BytesIO(content))
    except Exception as e:  # noqa: BLE001
        raise Invalid("Could not read this Word document") from e
    parts = [p.text for p in d.paragraphs if p.text.strip()]
    for t, table in enumerate(d.tables, 1):
        rows = [[c.text for c in r.cells] for r in table.rows]
        parts.append(f"[Table {t}]")
        parts += _rows_text(rows, [x.strip() for x in rows[0]] if rows else None)
    return "\n".join(parts)
def _xlsx(content: bytes) -> str:
    import openpyxl
    try:
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as e:  # noqa: BLE001
        raise Invalid("Could not read this spreadsheet") from e
    parts = []
    try:
        for ws in wb.worksheets:
            rows = list(ws.iter_rows(values_only=True, max_row=100_000))
            if not rows:
                continue
            header = ["" if v is None else str(v).strip() for v in rows[0]]
            parts.append(f"[Sheet {ws.title}]")
            parts += _rows_text(rows, header)
    finally:
        wb.close()
    return "\n".join(parts)
def extract_text(kind: str, content: bytes) -> str:
    if kind == "pdf":
        text = _pdf(content)
    elif kind == "docx":
        text = _docx(content)
    elif kind == "xlsx":
        text = _xlsx(content)
    else:
        raw = _decode(content)
        if kind == "html":
            text = _html(raw)
        elif kind == "json":
            try:
                text = "\n".join(_flatten(json.loads(raw)))
            except json.JSONDecodeError as e:
                raise Invalid(f"Invalid JSON: {e.msg}") from e
        elif kind == "csv":
            rows = list(csv.reader(io.StringIO(raw)))
            text = "\n".join(_rows_text(rows, [h.strip() for h in rows[0]] if rows else None))
        else:
            text = raw
    return text[:MAX_TEXT_CHARS]
def chunk_text(text: str, size: int = CHUNK_CHARS, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """~`size`-character chunks that break at paragraph, line or word boundaries and overlap by ~`overlap`."""
    text = re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t\r\f\v]+", " ", text)).strip()
    chunks, start, n = [], 0, len(text)
    while start < n:
        end = min(n, start + size)
        if end < n:
            floor = start + size // 2
            for sep in ("\n\n", "\n", ". ", " "):
                cut = text.rfind(sep, floor, end)
                if cut != -1:
                    end = cut + len(sep)
                    break
        piece = text[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= n:
            break
        nxt = max(end - overlap, start + 1)
        space = text.find(" ", nxt, end)
        start = space + 1 if space != -1 else nxt
    return chunks
# ============================================================================================ encrypted storage
FILE_MAGIC = b"MDOC1"
SAFE_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")
def storage_root() -> Path:
    st = _settings()
    return Path(st.knowledge_storage_dir) if st.knowledge_storage_dir else \
        Path(__file__).resolve().parents[3] / ".data" / "documents"
def _path(org_id: str, doc_id: str) -> Path:
    if not SAFE_ID.fullmatch(org_id) or not SAFE_ID.fullmatch(doc_id):
        raise Invalid("bad identifier")
    return storage_root() / org_id / f"{doc_id}.bin"
def _seal_file(doc_id: str, content: bytes) -> tuple[bytes, str]:
    key, nonce = os.urandom(32), os.urandom(12)
    wrapped = crypto.keyring().encrypt(key, f"document-key:{doc_id}")
    return FILE_MAGIC + nonce + AESGCM(key).encrypt(nonce, content, doc_id.encode()), wrapped
def read_original(doc: Document) -> bytes:
    blob = _path(doc.org_id, doc.id).read_bytes()
    if not blob.startswith(FILE_MAGIC):
        raise crypto.CryptoError("not an Extensyv document file")
    key = crypto.keyring().decrypt(doc.wrapped_key, f"document-key:{doc.id}")
    raw = blob[len(FILE_MAGIC):]
    return AESGCM(key).decrypt(raw[:12], raw[12:], doc.id.encode())
# ============================================================================================ access
def _active_member(s: Session, org_id: str, user_id: str) -> bool:
    from .orgs import get_membership
    user = s.get(User, user_id)
    m = get_membership(s, org_id, user_id) if user else None
    return bool(user and user.status == "active" and m and m.status == "active")
def access_predicate(s: Session, org_id: str, user_id: str) -> Callable[[Document], bool]:
    """Which documents of `org_id` `user_id` may see. Not an active member: none."""
    if not _active_member(s, org_id, user_id):
        return lambda d: False
    mine = set(s.exec(select(Mandate.extensyv_id).where(Mandate.user_id == user_id)).all())
    def ok(d: Document) -> bool:
        if d.org_id != org_id:
            return False
        if d.owner_id == user_id:
            return True
        if d.visibility == "org":
            return True
        return d.visibility == "extensyv" and d.extensyv_id is not None and d.extensyv_id in mine
    return ok
def can_see(s: Session, doc: Document, user_id: str) -> bool:
    return access_predicate(s, doc.org_id, user_id)(doc)
def get_visible(s: Session, org_id: str, document_id: str, user_id: str) -> Document:
    doc = s.get(Document, document_id)
    if not doc or doc.org_id != org_id or not can_see(s, doc, user_id):
        raise NotFound("Document not found")
    return doc
def list_documents(s: Session, org_id: str, user_id: str, extensyv_id: str | None) -> list[Document]:
    """The Extensyv's documents (or, with None, the library) that `user_id` may see, newest first."""
    q = select(Document).where(Document.org_id == org_id)
    q = q.where(Document.extensyv_id == extensyv_id) if extensyv_id else q.where(Document.extensyv_id == None)  # noqa: E711
    ok = access_predicate(s, org_id, user_id)
    return [d for d in s.exec(q.order_by(Document.created_at.desc())).all() if ok(d)]
def document_out(doc: Document, names: dict[str, str] | None = None) -> dict[str, Any]:
    return {"id": doc.id, "org_id": doc.org_id, "extensyv_id": doc.extensyv_id, "owner_id": doc.owner_id,
            "owner_name": (names or {}).get(doc.owner_id), "filename": doc.filename, "mime": doc.mime,
            "kind": doc.kind, "size": doc.size, "sha256": doc.sha256, "source": doc.source,
            "source_ref": doc.source_ref, "visibility": doc.visibility, "status": doc.status,
            "chunks": doc.chunk_count, "created_at": iso(doc.created_at)}
def chunks_of(s: Session, doc: Document, start: int = 0, count: int = 4) -> list[DocumentChunk]:
    return list(s.exec(select(DocumentChunk).where(DocumentChunk.document_id == doc.id,
                                                   DocumentChunk.ordinal >= max(0, start))
                       .order_by(DocumentChunk.ordinal).limit(max(1, count))).all())
def preview(s: Session, doc: Document, chars: int = PREVIEW_CHARS) -> str:
    out = ""
    for c in chunks_of(s, doc, 0, 3):
        out = c.text if not out else out + "\n" + c.text[CHUNK_OVERLAP // 2:]
        if len(out) >= chars:
            break
    return out[:chars]
# ============================================================================================ ingest / delete
def _clean_filename(name: str | None) -> str:
    base = re.split(r"[\\/]", name or "")[-1]
    base = re.sub(r"[\x00-\x1f\x7f\"<>|:*?]", "", base).strip(" .")
    return base[:200] or "document"
def _announce(doc: Document, event: str) -> None:
    payload = {"type": event, "document_id": doc.id, "visibility": doc.visibility}
    if doc.visibility == "private":
        hub.publish(payload, to_users={doc.owner_id})
    elif doc.extensyv_id:
        hub.publish(payload, doc.extensyv_id)
def ingest(s: Session, *, org_id: str, extensyv_id: str | None, owner_id: str, filename: str, content: bytes,
           mime: str | None, source: str = "upload", source_ref: str | None = None,
           visibility: str = "extensyv") -> Document:
    """Store a document: validate, sniff, extract, chunk, encrypt the original, index. Raises ServiceError."""
    st = _settings()
    filename = _clean_filename(filename)
    if source not in DOCUMENT_SOURCES:
        raise Invalid(f"source must be one of {list(DOCUMENT_SOURCES)}")
    if visibility not in DOCUMENT_VISIBILITY:
        raise Invalid(f"visibility must be one of {list(DOCUMENT_VISIBILITY)}")
    if extensyv_id is None and visibility == "extensyv":
        raise Invalid("Library documents are private or visible to the whole organization")
    if not content:
        raise Invalid("The file is empty")
    if len(content) > st.knowledge_max_bytes:
        raise Invalid(f"The file is larger than {st.knowledge_max_bytes // 1_000_000} MB")
    if not _active_member(s, org_id, owner_id):
        raise Forbidden("Only active members can add documents")
    if extensyv_id is not None:
        m = s.get(Extensyv, extensyv_id)
        if not m or m.org_id != org_id or s.exec(select(Mandate.id).where(
                Mandate.extensyv_id == extensyv_id, Mandate.user_id == owner_id)).first() is None:
            raise NotFound("Extensyv not found")
        if m.status == "closed":
            raise Conflict("The Extensyv is closed")
    kind, mime = detect(filename, content, mime)
    pieces = chunk_text(extract_text(kind, content))
    doc = Document(org_id=org_id, extensyv_id=extensyv_id, owner_id=owner_id, filename=filename, mime=mime, kind=kind,
                   size=len(content), sha256=hashlib.sha256(content).hexdigest(), source=source,
                   source_ref=(source_ref or None) and source_ref[:500], visibility=visibility,
                   status="ready" if pieces else "no_text", chunk_count=len(pieces))
    blob, doc.wrapped_key = _seal_file(doc.id, content)
    path = _path(org_id, doc.id)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(blob)
    try:
        s.add(doc)
        for i, text in enumerate(pieces):
            s.add(DocumentChunk(document_id=doc.id, org_id=org_id, ordinal=i, text=text, tokens=len(tokenize(text))))
        s.commit()
    except Exception:
        s.rollback()
        path.unlink(missing_ok=True)
        raise
    s.refresh(doc)
    invalidate(org_id)
    if extensyv_id:
        payload = {"document_id": doc.id, "visibility": visibility, "source": source}
        if visibility != "private":
            payload["filename"] = filename
        ledger.record(extensyv_id, "document_added", owner_id, payload)
    _announce(doc, "document_added")
    return doc
def delete_document(s: Session, *, org_id: str, document_id: str, actor_id: str, is_admin: bool,
                    ip: str | None = None) -> None:
    """The owner, or an organization admin, removes a document, its chunks and its stored file."""
    doc = s.get(Document, document_id)
    if not doc or doc.org_id != org_id or not (is_admin or can_see(s, doc, actor_id)):
        raise NotFound("Document not found")
    if doc.owner_id != actor_id and not is_admin:
        raise Forbidden("Only the document's owner or an organization admin can delete it")
    snapshot = Document(**doc.model_dump())
    s.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))
    s.delete(doc)
    s.commit()
    _path(org_id, snapshot.id).unlink(missing_ok=True)
    invalidate(org_id)
    audit.record(org_id, "document_deleted", actor_id, target_id=snapshot.id,
                 payload={"extensyv_id": snapshot.extensyv_id, "visibility": snapshot.visibility,
                          "sha256": snapshot.sha256}, ip=ip)
    if snapshot.extensyv_id:
        ledger.record(snapshot.extensyv_id, "document_removed", actor_id, {"document_id": snapshot.id})
    _announce(snapshot, "document_removed")
# ============================================================================================ BM25
STOPWORDS = set("a an and are as at be by for from has have in is it its of on or that the this to was were will "
                "with we you our not but can if so do does".split())
WORD = re.compile(r"\w+", re.UNICODE)
K1, B = 1.5, 0.75
def tokenize(text: str) -> list[str]:
    return [w for w in WORD.findall(text.lower()) if w not in STOPWORDS and (len(w) > 1 or w.isdigit())]
@dataclass
class _Index:
    signature: tuple
    chunks: list[tuple[str, str, int, int]] = field(default_factory=list)  # (chunk id, document id, ordinal, len)
    postings: dict[str, list[tuple[int, int]]] = field(default_factory=dict)  # term -> [(chunk index, tf)]
    avgdl: float = 1.0
    def search(self, terms: list[str], allowed: set[str], limit: int) -> list[tuple[float, int]]:
        n = len(self.chunks)
        scores: dict[int, float] = {}
        for term in set(terms):
            plist = self.postings.get(term)
            if not plist:
                continue
            idf = math.log((n - len(plist) + 0.5) / (len(plist) + 0.5) + 1.0)
            for ci, tf in plist:
                _, doc_id, _, length = self.chunks[ci]
                if doc_id not in allowed:
                    continue
                scores[ci] = scores.get(ci, 0.0) + idf * tf * (K1 + 1) / (tf + K1 * (1 - B + B * length / self.avgdl))
        return sorted(((sc, ci) for ci, sc in scores.items()), key=lambda x: (-x[0], x[1]))[:limit]
_indexes: dict[str, _Index] = {}
_index_lock = threading.Lock()
def invalidate(org_id: str | None = None) -> None:
    with _index_lock:
        if org_id is None:
            _indexes.clear()
        else:
            _indexes.pop(org_id, None)
def _signature(s: Session, org_id: str) -> tuple:
    # also catches changes made by another replica (count, newest, total chunks)
    row = s.exec(select(func.count(Document.id), func.max(Document.created_at), func.sum(Document.chunk_count))
                 .where(Document.org_id == org_id)).first()
    return tuple(str(v) for v in row)
def _index_for(s: Session, org_id: str) -> _Index:
    sig = _signature(s, org_id)
    with _index_lock:
        hit = _indexes.get(org_id)
        if hit and hit.signature == sig:
            return hit
    idx = _Index(signature=sig)
    total = 0
    rows = s.exec(select(DocumentChunk.id, DocumentChunk.document_id, DocumentChunk.ordinal, DocumentChunk.text)
                  .where(DocumentChunk.org_id == org_id)).all()
    for cid, did, ordinal, text in rows:
        toks = tokenize(text)
        ci = len(idx.chunks)
        idx.chunks.append((cid, did, ordinal, len(toks)))
        total += len(toks)
        for term, tf in Counter(toks).items():
            idx.postings.setdefault(term, []).append((ci, tf))
    idx.avgdl = (total / len(idx.chunks)) if idx.chunks else 1.0
    with _index_lock:
        _indexes[org_id] = idx
    return idx
def _excerpt(text: str, terms: list[str], width: int = 320) -> str:
    low = text.lower()
    pos = min((p for p in (low.find(t) for t in terms) if p >= 0), default=0)
    start = max(0, pos - width // 3)
    snippet = re.sub(r"\s+", " ", text[start:start + width]).strip()
    return ("..." if start else "") + snippet + ("..." if start + width < len(text) else "")
def search(s: Session, *, org_id: str, user_id: str, query: str, limit: int = 5, extensyv_id: str | None = None,
           include_own: bool = False) -> list[dict[str, Any]]:
    """BM25 passages from documents `user_id` may see. With `extensyv_id`, only that Extensyv's documents and the
    library (plus, with `include_own`, the person's own documents anywhere)."""
    terms = tokenize(query)
    if not terms:
        return []
    ok = access_predicate(s, org_id, user_id)
    docs = {d.id: d for d in s.exec(select(Document).where(Document.org_id == org_id)).all() if ok(d)}
    if extensyv_id is not None:
        docs = {k: d for k, d in docs.items()
                if d.extensyv_id in (extensyv_id, None) or (include_own and d.owner_id == user_id)}
    if not docs:
        return []
    idx = _index_for(s, org_id)
    out = []
    for score, ci in idx.search(terms, set(docs), max(1, min(limit, 20))):
        cid, did, ordinal, _ = idx.chunks[ci]
        chunk = s.get(DocumentChunk, cid)
        if chunk is None:
            continue
        out.append({"document_id": did, "filename": docs[did].filename, "chunk": ordinal,
                    "score": round(score, 4), "excerpt": _excerpt(chunk.text, terms)})
    return out
# ============================================================================================ check-ins
OPEN_STATUSES = ("pending", "defaulted")
MAX_OPEN_PER_DECISION = 3
POLL_SECONDS = 0.5
LATE_GRACE_SECONDS = 2.0  # a waiting agent polls at least this often; after it, nobody is waiting
_tasks: set[asyncio.Task] = set()
def checkin_out(c: CheckIn, *, with_answer: bool = True, decision_title: str | None = None) -> dict[str, Any]:
    return {"id": c.id, "extensyv_id": c.extensyv_id, "decision_id": c.decision_id, "decision_title": decision_title,
            "user_id": c.user_id, "question": c.question, "options": c.options, "default_answer": c.default_answer,
            "status": c.status, "answer": crypto.open_sealed(c.answer) if with_answer else None,
            "asked_at": iso(c.asked_at), "wait_until": iso(c.wait_until), "answered_at": iso(c.answered_at),
            "expires_at": iso(c.expires_at), "delivery": c.delivery}
def _notify_checkin(c: CheckIn, decision_title: str) -> None:
    with session_scope() as s:
        user = s.get(User, c.user_id)
    if not user:
        return
    wait = int(max(0, (to_utc(c.wait_until) - to_utc(c.asked_at)).total_seconds()))
    link = get_settings().public_url.rstrip("/") + "/checkins"
    notify.enqueue(user.email, f"Your agent has a question: {decision_title}",
                   f"While deliberating \"{decision_title}\", your agent asked you:\n\n{c.question}\n\n"
                   f"If you do not answer within {wait} seconds it proceeds with: {c.default_answer}\n"
                   f"You can still answer later (until {iso(c.expires_at)}); the agent will be told.\n\n"
                   f"Answer here: {link}\n", c.org_id)
    hub.publish({"type": "checkin_created", "checkin_id": c.id, "extensyv_id": c.extensyv_id,
                 "decision_id": c.decision_id, "question": c.question, "options": c.options,
                 "default_answer": c.default_answer, "expires_at": iso(c.expires_at)}, to_users={c.user_id})
    # channels get no question text: it may reveal the person's private position
    webhooks.emit(c.org_id, "checkin_created", f"{user.name}'s agent has a question",
                  f"Decision: {decision_title}", "/checkins",
                  {"checkin_id": c.id, "decision_id": c.decision_id, "user_id": c.user_id})
def create_checkin(s: Session, *, org_id: str, extensyv_id: str, decision_id: str, user_id: str, question: str,
                   default_answer: str, options: list[str] | None = None) -> CheckIn:
    question, default_answer = (question or "").strip(), (default_answer or "").strip()
    if not question or len(question) > 1500:
        raise Invalid("question must be 1 to 1500 characters")
    if not default_answer or len(default_answer) > 1000:
        raise Invalid("default_answer must be 1 to 1000 characters")
    opts = [o.strip()[:200] for o in (options or []) if isinstance(o, str) and o.strip()][:8]
    d, m = s.get(Decision, decision_id), s.get(Extensyv, extensyv_id)
    if not d or not m or d.extensyv_id != m.id or m.org_id != org_id:
        raise NotFound("decision not found")
    if d.status in ("decided", "failed"):
        raise Conflict("the decision is closed")
    if s.exec(select(Mandate.id).where(Mandate.extensyv_id == extensyv_id, Mandate.user_id == user_id)).first() is None:
        raise NotFound("no mandate")
    open_count = s.exec(select(func.count(CheckIn.id)).where(
        CheckIn.user_id == user_id, CheckIn.decision_id == decision_id,
        CheckIn.status.in_(OPEN_STATUSES))).one()
    if open_count >= MAX_OPEN_PER_DECISION:
        raise TooMany(f"You already have {MAX_OPEN_PER_DECISION} unanswered questions for your person on this "
                      "decision. Proceed with your defaults.")
    st, now = _settings(), utcnow()
    c = CheckIn(org_id=org_id, extensyv_id=extensyv_id, decision_id=decision_id, user_id=user_id, question=question,
                options=opts, default_answer=default_answer, asked_at=now,
                wait_until=now + timedelta(seconds=st.checkin_wait_seconds),
                expires_at=now + timedelta(hours=st.checkin_ttl_hours))
    s.add(c)
    s.commit()
    s.refresh(c)
    title = d.title
    hooks.emit("checkin_created", checkin_id=c.id, user_id=user_id)
    ledger.record(extensyv_id, "checkin_asked", f"agent:{user_id}", {"checkin_id": c.id}, decision_id)
    _notify_checkin(c, title)
    return c
def _peek(checkin_id: str) -> tuple[str, Any, Any]:
    with session_scope() as s:
        c = s.get(CheckIn, checkin_id)
        return (c.status, c.answer, to_utc(c.wait_until)) if c else ("missing", None, utcnow())
def _claim(checkin_id: str, delivery: str) -> bool:
    with session_scope() as s:
        n = s.execute(update(CheckIn).where(CheckIn.id == checkin_id, CheckIn.delivered_at == None)  # noqa: E711
                      .values(delivered_at=utcnow(), delivery=delivery)).rowcount
        s.commit()
    return bool(n)
def _to_defaulted(checkin_id: str) -> bool:
    with session_scope() as s:
        n = s.execute(update(CheckIn).where(CheckIn.id == checkin_id, CheckIn.status == "pending")
                      .values(status="defaulted")).rowcount
        s.commit()
    return bool(n)
async def wait_for_answer(checkin_id: str, org_id: str) -> str | None:
    """Poll until the person answers (the answer) or the wait ends (None: the agent proceeds with its default)."""
    with tenancy.as_tenant(org_id):
        while True:
            status, answer, wait_until = await asyncio.to_thread(_peek, checkin_id)
            if status == "answered":
                await asyncio.to_thread(_claim, checkin_id, "in_wait")
                return crypto.open_sealed(answer)
            if status != "pending":
                return None
            remaining = (wait_until - utcnow()).total_seconds()
            if remaining <= 0:
                if await asyncio.to_thread(_to_defaulted, checkin_id):
                    return None
                continue  # answered at the last moment
            await asyncio.sleep(min(POLL_SECONDS, remaining))
def answer_checkin(s: Session, checkin_id: str, user_id: str, answer: str) -> CheckIn:
    """The principal answers. Late answers (the agent already proceeded) are posted into the decision."""
    c = s.get(CheckIn, checkin_id)
    if not c or c.user_id != user_id:
        raise NotFound("Check-in not found")
    answer = (answer or "").strip()
    if not answer or len(answer) > 2000:
        raise Invalid("answer must be 1 to 2000 characters")
    if c.status not in OPEN_STATUSES:
        raise Conflict(f"This question is already {c.status}")
    prior, now = c.status, utcnow()
    n = s.execute(update(CheckIn).where(CheckIn.id == c.id, CheckIn.status.in_(OPEN_STATUSES))
                  .values(status="answered", answer=crypto.seal(user_id, answer), answered_at=now)).rowcount
    s.commit()
    if not n:
        raise Conflict("This question was closed in the meantime")
    s.refresh(c)
    # the ledger API reveals sealed values to every reader, so the answer itself is not ledgered
    ledger.record(c.extensyv_id, "checkin_answered", user_id, {"checkin_id": c.id}, c.decision_id)
    hub.publish({"type": "checkin_answered", "checkin_id": c.id, "decision_id": c.decision_id},
                to_users={user_id})
    if prior == "defaulted" or now > to_utc(c.wait_until) + timedelta(seconds=LATE_GRACE_SECONDS):
        _kick_late_delivery(c.id)
    return c
def _kick_late_delivery(checkin_id: str) -> None:
    from ..runtime import get_runtime
    try:
        rt = get_runtime()
    except RuntimeError:
        return  # the scheduler's deliver_late_answers picks it up
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        loop = None
    if loop is not None:
        task = loop.create_task(deliver_late_answers(rt, checkin_id))
        _tasks.add(task)
        task.add_done_callback(_tasks.discard)
    elif hub.loop is not None and hub.loop.is_running():
        asyncio.run_coroutine_threadsafe(deliver_late_answers(rt, checkin_id), hub.loop)
def _is_late(c: CheckIn, now) -> bool:  # noqa: ANN001
    wait_until = to_utc(c.wait_until)
    return (c.answered_at is not None and to_utc(c.answered_at) >= wait_until) or \
        now > wait_until + timedelta(seconds=LATE_GRACE_SECONDS)
async def deliver_late_answers(rt, checkin_id: str | None = None) -> int:  # noqa: ANN001
    """Post answers that arrived after the agent stopped waiting as the person's directive in the decision, so
    the next round sees them. Idempotent; the scheduler should call it periodically as a backstop."""
    from ..orchestrator.authority import AuthorityError
    from . import messages
    now = utcnow()
    with session_scope() as s:
        q = select(CheckIn).where(CheckIn.status == "answered", CheckIn.delivered_at == None)  # noqa: E711
        if checkin_id:
            q = q.where(CheckIn.id == checkin_id)
        due = [(c.id, c.org_id, c.decision_id, c.user_id, c.answer) for c in s.exec(q.limit(100)).all()
               if _is_late(c, now)]
    posted = 0
    for cid, org_id, decision_id, user_id, sealed in due:
        if not await asyncio.to_thread(_claim, cid, "directive"):
            continue
        with tenancy.as_tenant(org_id):
            text = crypto.open_sealed(sealed)
            try:
                with session_scope() as s:
                    d = s.get(Decision, decision_id)
                    closed = not d or d.status in ("decided", "failed")
                if closed or text == crypto.ERASED:
                    raise Conflict("decision closed or answer erased")
                await messages.post_human(rt, user_id=user_id, decision_id=decision_id,
                                          content=f"Answer to my agent: {text}", kind="directive",
                                          meta={"checkin_id": cid})
                posted += 1
            except (AuthorityError, Conflict) as e:
                log.info("late check-in answer %s not posted: %s", cid, e)
                with session_scope() as s:
                    s.execute(update(CheckIn).where(CheckIn.id == cid).values(delivery="undeliverable"))
                    s.commit()
            except Exception:  # noqa: BLE001 - release the claim so the scheduler retries
                log.exception("late check-in answer %s failed", cid)
                with session_scope() as s:
                    s.execute(update(CheckIn).where(CheckIn.id == cid).values(delivered_at=None, delivery=None))
                    s.commit()
    return posted
def expire_checkins() -> int:
    """Unanswered check-ins past CHECKIN_TTL_HOURS become expired. Scheduler duty (platform scope)."""
    with session_scope() as s:
        n = s.execute(update(CheckIn).where(CheckIn.status.in_(OPEN_STATUSES), CheckIn.expires_at < utcnow())
                      .values(status="expired")).rowcount
        s.commit()
    return n or 0
