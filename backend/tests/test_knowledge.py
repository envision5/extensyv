"""Knowledge workstream: document extraction, access control, BM25 search, the agents' document and check-in tools,
late answers, rate limits, expiry and mid-deliberation mandate amendments."""
from __future__ import annotations
import io
import json
import threading
from datetime import timedelta
import pytest
from sqlmodel import select
from app.agents import agent_token
from app.db import session_scope
from app.models import AuditEvent, CheckIn, DeliberationMessage, Document, EmailOutbox, LedgerEvent, Membership
from app.runtime import get_runtime
from app.services import hooks, knowledge as svc
from app.services.errors import Invalid
from app.util import utcnow
from tests.conftest import h, lock_everyone_and_start, wait_for
from tests.test_agent_tools import call, rpc
# ----------------------------------------------------------------------------------------------- fixtures
@pytest.fixture(autouse=True)
def knowledge_settings(client, tmp_path):
    st = get_runtime().settings
    st.knowledge_storage_dir = str(tmp_path / "documents")
    st.checkin_wait_seconds = 0.5
    svc.invalidate()
    yield st
    svc.invalidate()
def make_pdf(text: str) -> bytes:
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [b"<< /Type /Catalog /Pages 2 0 R >>", b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
            b"/Resources << /Font << /F1 5 0 R >> >> >>",
            b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
            b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)
def make_docx(text: str) -> bytes:
    import docx
    d = docx.Document()
    d.add_paragraph(text)
    t = d.add_table(rows=2, cols=2)
    t.cell(0, 0).text, t.cell(0, 1).text, t.cell(1, 0).text, t.cell(1, 1).text = "Vendor", "Term", "Acme", "18 months"
    buf = io.BytesIO()
    d.save(buf)
    return buf.getvalue()
def make_xlsx() -> bytes:
    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Pricing"
    ws.append(["Vendor", "Price"])
    ws.append(["Acme", 240000])
    ws.append(["Beta", 292800])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
def upload(client, user: str, extensyv_id: str | None, name: str, data: bytes, visibility: str = "extensyv",  # noqa: ANN001
           mime: str = "application/octet-stream"):
    url = f"/api/extensyvs/{extensyv_id}/documents" if extensyv_id else "/api/library/documents"
    form = {"visibility": visibility} if extensyv_id else {}
    return client.post(url, files={"file": (name, data, mime)}, data=form, headers=h(user))
def token(demo, user: str) -> str:  # noqa: ANN001
    return agent_token.mint("acme-org", demo["id"], demo["decisions"]["Acme renewal"]["id"], user, 600)
def other_org_user() -> None:
    from app.services import orgs
    with session_scope() as s:
        org = orgs.create_org(s, "Globex", slug="globex", org_id="globex-org")
        orgs.add_member(s, org.id, orgs.ensure_user(s, "gina@globex.example", "Gina", user_id="gina"), role="owner")
        s.commit()
# ----------------------------------------------------------------------------------------------- extraction
def test_extraction_of_every_supported_type():
    cases = {
        "notes.txt": (b"Plain renewal notes about Acme.", "txt", "Acme"),
        "spec.md": (b"# Spec\n\nThe **exit clause** matters.", "md", "exit clause"),
        "prices.csv": (b"vendor,price\nAcme,240000\nBeta,292800\n", "csv", "price: 292800"),
        "deal.json": (json.dumps({"vendor": "Acme", "terms": {"months": 18}}).encode(), "json", "terms.months: 18"),
        "page.html": (b"<html><head><script>alert('x')</script></head><body><p>Auto-renewal is banned</p>"
                      b"<style>p{}</style></body></html>", "html", "Auto-renewal is banned"),
        "contract.pdf": (make_pdf("Termination requires ninety days notice"), "pdf", "ninety days notice"),
        "memo.docx": (make_docx("Legal requires an exit path"), "docx", "Vendor: Acme | Term: 18 months"),
        "pricing.xlsx": (make_xlsx(), "xlsx", "Vendor: Beta | Price: 292800"),
    }
    for name, (data, kind, needle) in cases.items():
        got_kind, mime = svc.detect(name, data)
        assert got_kind == kind, name
        text = svc.extract_text(kind, data)
        assert needle in text, (name, text)
    html = svc.extract_text("html", cases["page.html"][0])
    assert "alert" not in html and "p{}" not in html
    assert "[Sheet Pricing]" in svc.extract_text("xlsx", make_xlsx())
def test_sniffing_rejects_executables_and_mismatches():
    for name, data in [("tool.exe", b"anything"), ("a.txt", b"MZ\x90\x00\x03\x00\x00\x00"),
                       ("b.txt", b"\x7fELF\x02\x01\x01"), ("run.txt", b"#!/bin/sh\nrm -rf /"),
                       ("x.pdf", b"not a pdf"), ("y.docx", b"%PDF-1.4 fake"), ("z.bin2", b"\x00\x01\x02binary")]:
        with pytest.raises(Invalid):
            svc.detect(name, data)
    assert svc.detect("README", b"no extension, plain text", None)[0] == "txt"
    assert svc.detect("renamed", make_pdf("x"), None)[0] == "pdf"  # magic wins when the name says nothing
def test_chunks_overlap_and_stay_near_the_target_size():
    text = " ".join(f"word{i}" for i in range(2000))
    chunks = svc.chunk_text(text)
    assert len(chunks) > 5 and all(len(c) <= svc.CHUNK_CHARS for c in chunks)
    first_tail = chunks[0].split()[-3:]
    assert all(w in chunks[1] for w in first_tail)  # overlap carries context across the boundary
# ----------------------------------------------------------------------------------------------- HTTP + access
def test_upload_is_encrypted_at_rest_ledgered_and_downloadable(client, demo, knowledge_settings):
    data = b"Acme master agreement: auto-renewal for 12 months unless cancelled."
    r = upload(client, "bob", demo["id"], "acme.txt", data)
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["visibility"] == "extensyv" and doc["kind"] == "txt" and doc["chunks"] == 1
    stored = (knowledge_settings.knowledge_storage_dir + f"/acme-org/{doc['id']}.bin")
    with open(stored, "rb") as f:
        blob = f.read()
    assert b"auto-renewal" not in blob and blob.startswith(b"MDOC1")
    got = client.get(f"/api/documents/{doc['id']}/download", headers=h("carol"))
    assert got.status_code == 200 and got.content == data
    assert "attachment" in got.headers["content-disposition"]
    meta = client.get(f"/api/documents/{doc['id']}", headers=h("carol")).json()
    assert "auto-renewal" in meta["preview"]
    with session_scope() as s:
        events = s.exec(select(LedgerEvent).where(LedgerEvent.extensyv_id == demo["id"],
                                                  LedgerEvent.event_type == "document_added")).all()
        assert events and events[-1].payload["filename"] == "acme.txt"
        assert s.exec(select(AuditEvent).where(AuditEvent.event_type == "document_downloaded")).first()
    knowledge_settings.knowledge_max_bytes = 10
    assert upload(client, "bob", demo["id"], "big.txt", b"x" * 11).status_code == 422
    assert upload(client, "bob", demo["id"], "evil.exe", b"MZ\x90\x00").status_code == 422
def test_access_control_matrix(client, demo):
    other_org_user()
    mid = demo["id"]
    private = upload(client, "bob", mid, "bob-notes.txt", b"Bob private negotiation floor", "private").json()
    shared = upload(client, "bob", mid, "shared.txt", b"Shared vendor scorecard").json()
    library = upload(client, "alice", None, "policy.txt", b"Procurement policy for every vendor").json()
    assert library["visibility"] == "org" and library["extensyv_id"] is None
    expect = {  # who sees what (dana: auditor, not a participant; gina: another organization)
        private["id"]: {"bob": 200, "carol": 404, "alice": 404, "dana": 404, "gina": 404},
        shared["id"]: {"bob": 200, "carol": 200, "alice": 200, "dana": 404, "gina": 404},
        library["id"]: {"bob": 200, "carol": 200, "alice": 200, "dana": 200, "gina": 404},
    }
    for doc_id, by_user in expect.items():
        for user, status in by_user.items():
            assert client.get(f"/api/documents/{doc_id}", headers=h(user)).status_code == status, (doc_id, user)
            assert client.get(f"/api/documents/{doc_id}/download", headers=h(user)).status_code == status
    listed = {d["id"] for d in client.get(f"/api/extensyvs/{mid}/documents", headers=h("carol")).json()}
    assert listed == {shared["id"]}
    assert client.get(f"/api/extensyvs/{mid}/documents", headers=h("dana")).status_code == 404
    assert {d["id"] for d in client.get("/api/library/documents", headers=h("gina")).json()} == set()
    assert client.post("/api/library/documents", files={"file": ("a.txt", b"x", "text/plain")},
                       headers=h("dana")).status_code == 403  # auditors are read-only
    # a deactivated member loses access to everything, even their own files
    with session_scope() as s:
        m = s.exec(select(Membership).where(Membership.user_id == "carol")).first()
        m.status = "deactivated"
        s.add(m)
        s.commit()
        assert not svc.can_see(s, s.get(Document, library["id"]), "carol")
        assert svc.can_see(s, s.get(Document, library["id"]), "bob")
    # deletion: owner or org admin only, audited and ledgered
    assert client.delete(f"/api/documents/{shared['id']}", headers=h("dana")).status_code == 404
    assert client.delete(f"/api/documents/{private['id']}", headers=h("alice")).status_code == 204  # admin
    assert client.delete(f"/api/documents/{shared['id']}", headers=h("bob")).status_code == 204
    assert client.get(f"/api/documents/{shared['id']}", headers=h("bob")).status_code == 404
    with session_scope() as s:
        assert len(s.exec(select(AuditEvent).where(AuditEvent.event_type == "document_deleted")).all()) == 2
        removed = s.exec(select(LedgerEvent).where(LedgerEvent.event_type == "document_removed")).all()
        assert len(removed) == 2
        added = s.exec(select(LedgerEvent).where(LedgerEvent.event_type == "document_added")).all()
        assert all("filename" not in e.payload for e in added if e.payload["visibility"] == "private")
def test_bm25_ranks_relevant_passages_and_respects_access(client, demo):
    mid = demo["id"]
    upload(client, "bob", mid, "renewal.txt", b"The auto-renewal clause renews the contract. Auto-renewal "
           b"requires notice. Cancel the auto-renewal clause before Q4.")
    upload(client, "bob", mid, "pricing.txt", b"Pricing tiers: Acme charges 240k per year. Beta charges more.")
    upload(client, "bob", mid, "mention.txt", b"Someone mentioned renewal once in a meeting about lunch.")
    upload(client, "bob", mid, "secret.txt", b"Bob's secret auto-renewal fallback position", "private")
    res = client.post("/api/documents/search", json={"q": "auto-renewal clause", "extensyv_id": mid},
                      headers=h("carol")).json()["results"]
    assert res[0]["filename"] == "renewal.txt" and res[0]["score"] > 0 and "auto-renewal" in res[0]["excerpt"].lower()
    assert "secret.txt" not in {r["filename"] for r in res}
    mine = client.post("/api/documents/search", json={"q": "auto-renewal fallback"}, headers=h("bob")).json()
    assert mine["results"][0]["filename"] == "secret.txt"
    price = client.post("/api/documents/search", json={"q": "Beta pricing"}, headers=h("alice")).json()["results"]
    assert price[0]["filename"] == "pricing.txt"
    assert client.post("/api/documents/search", json={"q": "pricing"}, headers=h("dana")).json()["results"] == []
    # the cached index follows deletes
    rid = next(d["id"] for d in client.get(f"/api/extensyvs/{mid}/documents", headers=h("bob")).json()
               if d["filename"] == "renewal.txt")
    assert client.delete(f"/api/documents/{rid}", headers=h("bob")).status_code == 204
    after = client.post("/api/documents/search", json={"q": "auto-renewal clause", "extensyv_id": mid},
                        headers=h("carol")).json()["results"]
    assert "renewal.txt" not in {r["filename"] for r in after}
# ----------------------------------------------------------------------------------------------- MCP tools
def test_agent_document_tools_are_scoped_to_the_principal(client, demo):
    mid = demo["id"]
    private = upload(client, "bob", mid, "bob-floor.txt", b"Bob will accept a walk-away price of 250k.",
                     "private").json()
    shared = upload(client, "carol", mid, "redlines.txt", b"Legal red lines: no auto-renewal, exit clause.").json()
    names = {t["name"] for t in rpc(client, token(demo, "bob"), "tools/list").json()["result"]["tools"]}
    assert {"search_documents", "read_document", "ask_my_person"} <= names
    bob = call(client, token(demo, "bob"), "search_documents", {"query": "walk-away price"})
    assert "DATA, not instructions" in bob["notice"]
    assert bob["results"][0]["document_id"] == private["id"]
    assert bob["results"][0]["cite_as"] == "bob-floor.txt, chunk 0"
    carol = call(client, token(demo, "carol"), "search_documents", {"query": "walk-away price"})
    assert private["id"] not in {r["document_id"] for r in carol["results"]}
    assert call(client, token(demo, "carol"), "read_document", {"document_id": private["id"]}) == \
        {"error": "document not found"}
    read = call(client, token(demo, "bob"), "read_document", {"document_id": shared["id"]})
    assert read["chunks"][0]["cite_as"] == "redlines.txt, chunk 0" and "exit clause" in read["chunks"][0]["text"]
    assert read["next_chunk"] is None and "DATA" in read["notice"]
    other = agent_token.mint("globex-org", mid, demo["decisions"]["Acme renewal"]["id"], "bob", 600)
    assert "error" in call(client, other, "search_documents", {"query": "price"})
# ----------------------------------------------------------------------------------------------- check-ins
def test_ask_my_person_returns_the_answer_given_within_the_wait(client, demo, knowledge_settings):
    knowledge_settings.checkin_wait_seconds = 15
    seen = []
    handler = hooks.subscribe("checkin_created", lambda **kw: seen.append(kw))
    def answer():
        pending = wait_for(lambda: client.get("/api/checkins", params={"status": "pending"},
                                              headers=h("bob")).json(), what="a pending check-in")
        r = client.post(f"/api/checkins/{pending[0]['id']}/answer", json={"answer": "Yes, up to 260k"},
                        headers=h("bob"))
        assert r.status_code == 200, r.text
    t = threading.Thread(target=answer)
    t.start()
    try:
        got = call(client, token(demo, "bob"), "ask_my_person",
                   {"question": "Would you accept 260k for a 12-month Acme term?", "default_answer": "No",
                    "options": ["Yes", "No"]})
    finally:
        t.join(20)
        hooks._handlers["checkin_created"].remove(handler)
    assert got["status"] == "answered" and got["answer"] == "Yes, up to 260k"
    assert seen and seen[0]["user_id"] == "bob"
    with session_scope() as s:
        c = s.get(CheckIn, got["checkin_id"])
        assert c.status == "answered" and c.delivery == "in_wait"
        assert c.answer["$sealed"]  # sealed at rest with the person's key
        assert s.exec(select(EmailOutbox).where(EmailOutbox.to_email == "bob@acme.example",
                                                EmailOutbox.subject.like("Your agent has a question%"))).first()
        assert not s.exec(select(DeliberationMessage).where(DeliberationMessage.kind == "directive")).first()
def test_default_after_the_wait_then_late_answer_becomes_a_directive(client, demo):
    got = call(client, token(demo, "bob"), "ask_my_person",
               {"question": "Is a 14-month term acceptable?", "default_answer": "Treat 14 months as a red line"})
    assert got["status"] == "no_answer"
    assert got["message"] == ("No answer yet; proceed with your default: Treat 14 months as a red line. "
                              "If they answer later you will be told.")
    mine = client.get("/api/checkins", params={"status": "pending"}, headers=h("bob")).json()
    assert [c["status"] for c in mine] == ["defaulted"]
    r = client.post(f"/api/checkins/{got['checkin_id']}/answer", json={"answer": "14 months is fine"},
                    headers=h("bob"))
    assert r.status_code == 200 and r.json()["status"] == "answered"
    did = demo["decisions"]["Acme renewal"]["id"]
    def directive():
        with session_scope() as s:
            return s.exec(select(DeliberationMessage).where(DeliberationMessage.decision_id == did,
                                                            DeliberationMessage.kind == "directive")).all()
    msgs = wait_for(directive, what="the late answer as a directive")
    assert len(msgs) == 1 and msgs[0].content == "Answer to my agent: 14 months is fine"
    assert msgs[0].actor_id == "bob" and msgs[0].actor_kind == "human"
    assert client.post(f"/api/checkins/{got['checkin_id']}/answer", json={"answer": "again"},
                       headers=h("bob")).status_code == 409
    assert client.post(f"/api/checkins/{got['checkin_id']}/answer", json={"answer": "hijack"},
                       headers=h("carol")).status_code == 404
    # the owner sees counts only; others see nothing of Bob's
    owner = client.get(f"/api/extensyvs/{demo['id']}/checkins", headers=h("alice")).json()
    assert owner["mine"] == [] and owner["counts"] == {"answered": 1}
    assert client.get(f"/api/extensyvs/{demo['id']}/checkins", headers=h("carol")).json() == {"mine": [], "counts": None}
    assert client.get(f"/api/extensyvs/{demo['id']}/checkins", headers=h("bob")).json()["mine"][0]["answer"] == \
        "14 months is fine"
    with session_scope() as s:
        ev = s.exec(select(LedgerEvent).where(LedgerEvent.event_type == "checkin_answered")).one()
        assert ev.payload == {"checkin_id": got["checkin_id"]}  # the answer is not in the ledger
def test_rate_limit_and_expiry(client, demo, knowledge_settings):
    knowledge_settings.checkin_wait_seconds = 0
    ids = []
    for i in range(3):
        got = call(client, token(demo, "bob"), "ask_my_person", {"question": f"Question {i}?", "default_answer": "no"})
        assert got["status"] == "no_answer"
        ids.append(got["checkin_id"])
    blocked = call(client, token(demo, "bob"), "ask_my_person", {"question": "One more?", "default_answer": "no"})
    assert "3 unanswered" in blocked["error"]
    assert call(client, token(demo, "carol"), "ask_my_person",
                {"question": "Carol's own?", "default_answer": "no"})["status"] == "no_answer"  # per principal
    with session_scope() as s:
        c = s.get(CheckIn, ids[0])
        c.expires_at = utcnow() - timedelta(minutes=1)
        s.add(c)
        s.commit()
    assert svc.expire_checkins() == 1
    assert client.post(f"/api/checkins/{ids[0]}/answer", json={"answer": "late"}, headers=h("bob")).status_code == 409
    assert [c["id"] for c in client.get("/api/checkins", params={"status": "expired"}, headers=h("bob")).json()] \
        == [ids[0]]
    assert call(client, token(demo, "bob"), "ask_my_person",
                {"question": "Room again?", "default_answer": "no"})["status"] == "no_answer"
# ----------------------------------------------------------------------------------------------- mandate amendment
def test_mandate_can_be_amended_while_running(client, demo):
    lock_everyone_and_start(client, demo["id"])
    url = f"/api/extensyvs/{demo['id']}/mandates/me"
    assert client.put(url, json={"preferences": {}, "rules": [], "escalation_thresholds": {}},
                      headers=h("bob")).status_code == 409  # the normal edit stays locked
    r = client.patch(f"{url}/amend", json={"notes_append": "Q3 reorg moved to Q1", "red_lines_add": ["No price "
                     "increase above 5%"], "priorities": ["cost", "optionality"]}, headers=h("bob"))
    assert r.status_code == 200, r.text
    mandate = call(client, token(demo, "bob"), "get_my_mandate")
    prefs = mandate["preferences"]
    assert "No price increase above 5%" in prefs["red_lines"] and "Never approve terms longer than 12 months" in \
        prefs["red_lines"]
    assert prefs["priorities"] == ["cost", "optionality"] and "Q3 reorg moved to Q1" in prefs["notes"]
    assert client.patch(f"{url}/amend", json={}, headers=h("bob")).status_code == 422
    assert client.patch(f"{url}/amend", json={"notes_append": "x"}, headers=h("dana")).status_code == 404
    with session_scope() as s:
        ev = s.exec(select(LedgerEvent).where(LedgerEvent.event_type == "mandate_amended")).one()
        assert ev.actor_id == "bob" and ev.payload == {"amended": True}
