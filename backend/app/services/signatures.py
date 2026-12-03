"""Signature requests: a document that named people of an Extensyv sign.
This is a simple electronic signature. What it proves: a person signed in to Extensyv with their own account, typed their name,
said they meant to sign, and did so against the hash of the exact text they were shown. Every signature carries a keyed seal
over those facts, is never changed after it is written, and is repeated in the Extensyv's ledger. `verify` recomputes the
document hash and every seal and compares them with the ledger, so an edited or removed signature is reported. It is not a
qualified signature (eIDAS) and does not replace one where the law asks for it.
Software never signs. `sign` and `decline` take the signer's own id; the request, the text and the signer list are frozen when
the request is created, and a request that must change is cancelled and made again."""
from __future__ import annotations
import re
import unicodedata
from datetime import datetime
from typing import Any
from sqlalchemy import update
from sqlmodel import Session, select
from .. import crypto
from ..db import session_scope
from ..models import Extensyv, Signature, SignatureRequest, User
from ..orchestrator.authority import AuthorityError
from ..util import iso, to_utc, utcnow
from . import followups, ledger
from .errors import Conflict, Forbidden, Invalid, NotFound
MAX_BODY, MAX_SIGNERS = 200_000, 50
SOURCES = ("text", "minutes")
def normalize_name(name: str) -> str:
    """The comparison form of a name: Unicode-normalised, case-folded, single spaces."""
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", name or "")).strip().casefold()
def minutes_text(s: Session, m: Extensyv) -> str:
    """The Extensyv's minutes as plain text. The ledger's integrity line is left out: it changes as the ledger grows, and a
    document a person signs must not."""
    from . import minutes
    rec = minutes.extensyv_record(s, m)
    lines = [rec["title"], f"{rec['organization']} - convened by {rec['convened_by']} - {rec['start_time']}", ""]
    if rec["objective"]:
        lines += [rec["objective"], ""]
    lines.append("Attendees: " + "; ".join(f"{a['name']} ({a['authority']})" for a in rec["attendees"]))
    for d in rec["decisions"]:
        lines += ["", d["title"]]
        if d["description"]:
            lines.append(d["description"])
        lines.append("Options: " + "; ".join(o["label"] for o in d["options"]))
        lines.append(f"Decider: {d['decider']}. Rule: {d['rule_text']}.")
        lines.append(f"Result: {d['result']}.")
        if d["resolution"]:
            lines.append(d["resolution"])
    return "\n".join(lines)
# ----------------------------------------------------------------------------------------------- creating
def _signers(s: Session, m: Extensyv, raw: list[Any] | None) -> list[dict]:
    items = raw or []
    if not 1 <= len(items) <= MAX_SIGNERS:
        raise Invalid(f"A request needs 1 to {MAX_SIGNERS} signers")
    out: list[dict] = []
    for item in items:
        ref = item.get("user_id") if isinstance(item, dict) else item
        role = followups.clean_text(item.get("role") if isinstance(item, dict) else "", "role", 60)
        for uid in followups.people(s, m, [ref]):
            if all(x["user_id"] != uid for x in out):
                out.append({"user_id": uid, "role": role})
    if len(out) > MAX_SIGNERS:
        raise Invalid(f"At most {MAX_SIGNERS} signers")
    return out
def create(s: Session, *, extensyv_id: str, actor_id: str, title: str, signers: list[Any], body: str | None = None,
           source: str = "text", ordered: bool = False, due_at: datetime | None = None,
           flow_step_id: str | None = None) -> SignatureRequest:
    m = followups.for_owner(s, extensyv_id, actor_id, "request_signatures")
    if source not in SOURCES:
        raise Invalid(f"source must be one of {list(SOURCES)}")
    text = minutes_text(s, m) if source == "minutes" else followups.clean_text(body, "body", MAX_BODY, required=True)
    people = _signers(s, m, signers)
    r = SignatureRequest(org_id=m.org_id, extensyv_id=m.id, flow_step_id=flow_step_id, source=source, body=text,
                         body_hash=followups.text_hash(text), signers=people, ordered=bool(ordered),
                         title=followups.clean_text(title, "title", 300, required=True),
                         due_at=followups.future(due_at, "due_at"), created_by=actor_id)
    s.add(r)
    s.commit()
    ledger.record(m.id, "signature_requested", actor_id, {
        "request_id": r.id, "body_hash": r.body_hash, "source": source, "ordered": r.ordered,
        "signers": [x["user_id"] for x in people], "due_at": iso(r.due_at), "flow_step_id": flow_step_id,
        "title": crypto.seal(actor_id, r.title)})
    followups.tell(s, m, [x["user_id"] for x in people if x["user_id"] != actor_id], f"Please sign: {r.title}",
                   f"You are asked to sign \"{r.title}\" in \"{m.title}\"." + (f" Please do so by {iso(r.due_at)}." if r.due_at else ""))
    followups.changed("signature", r.id, m.id, flow_step_id, event="created")
    return r
# ----------------------------------------------------------------------------------------------- signing
def _get(s: Session, request_id: str) -> SignatureRequest:
    r = s.get(SignatureRequest, request_id)
    if r is None:
        raise NotFound("Signature request not found")
    return r
def _rows(s: Session, request_id: str) -> dict[str, Signature]:
    return {x.user_id: x for x in s.exec(select(Signature).where(Signature.request_id == request_id)).all()}
def answered_ids(s: Session, request_id: str) -> set[str]:
    """Signers who have signed or declined."""
    return set(_rows(s, request_id))
def _seal(r: SignatureRequest, user_id: str, action: str, typed_name: str, at: datetime) -> str:
    return crypto.keyring().mac(
        f"signature|{r.id}|{user_id}|{action}|{r.body_hash}|{normalize_name(typed_name)}|{iso(at)}")
def _turn(r: SignatureRequest, rows: dict[str, Signature], user_id: str) -> tuple[bool, str | None]:
    """(it is this signer's turn, the user id they wait for). In a parallel request everyone's turn is now."""
    if not r.ordered:
        return True, None
    for x in r.signers:
        if x["user_id"] == user_id:
            return True, None
        row = rows.get(x["user_id"])
        if row is None or row.action != "signed":
            return False, x["user_id"]
    return True, None
def _open(s: Session, r: SignatureRequest) -> None:
    if r.status != "open":
        raise Conflict(f"This request is {r.status}")
    if r.due_at is not None and to_utc(r.due_at) <= utcnow():
        expire(r.id)
        raise Conflict("This request has expired")
def sign(s: Session, request_id: str, user_id: str, *, typed_name: str, body_hash: str, intent: bool) -> Signature:
    """`user_id` signs the document whose hash is `body_hash`. The caller is the only signer a call can name."""
    r = _get(s, request_id)
    _open(s, r)
    if user_id not in {x["user_id"] for x in r.signers}:
        raise Forbidden("You are not asked to sign this")
    rows = _rows(s, r.id)
    if user_id in rows:
        raise Conflict("You have already answered this request")
    ok, waits = _turn(r, rows, user_id)
    if not ok:
        raise Conflict(f"It is not your turn yet: waiting for {followups.names(s, [waits]).get(waits, waits)}")
    if not intent:
        raise Invalid("Confirm that you mean to sign")
    if body_hash != r.body_hash:
        raise Invalid("The document you were shown is not the one on record: reload it and read it again")
    user = s.get(User, user_id)
    if normalize_name(typed_name) != normalize_name(user.name):
        raise Invalid("Type your name exactly as it appears on your account")
    at = utcnow()
    sig = Signature(org_id=r.org_id, extensyv_id=r.extensyv_id, request_id=r.id, user_id=user_id, action="signed",
                    typed_name=typed_name.strip()[:200], body_hash=r.body_hash, signed_at=at,
                    seal=_seal(r, user_id, "signed", typed_name, at))
    s.add(sig)
    s.commit()
    ledger.record(r.extensyv_id, "signature_signed", user_id, {
        "request_id": r.id, "signature_id": sig.id, "body_hash": r.body_hash, "seal": sig.seal,
        "typed_name": crypto.seal(user_id, sig.typed_name)})
    _complete_if_done(s, r.id)
    followups.changed("signature", r.id, r.extensyv_id, r.flow_step_id, event="signed")
    return sig
def decline(s: Session, request_id: str, user_id: str, reason: str) -> Signature:
    """A signer refuses. The request stops: nobody else can sign it, and the owner is told."""
    r = _get(s, request_id)
    _open(s, r)
    if user_id not in {x["user_id"] for x in r.signers}:
        raise Forbidden("You are not asked to sign this")
    if user_id in _rows(s, r.id):
        raise Conflict("You have already answered this request")
    reason = followups.clean_text(reason, "reason", 2000)
    user = s.get(User, user_id)
    at = utcnow()
    sig = Signature(org_id=r.org_id, extensyv_id=r.extensyv_id, request_id=r.id, user_id=user_id, action="declined",
                    typed_name=user.name, reason=reason, body_hash=r.body_hash, signed_at=at,
                    seal=_seal(r, user_id, "declined", user.name, at))
    s.add(sig)
    claimed = s.execute(update(SignatureRequest).where(SignatureRequest.id == r.id, SignatureRequest.status == "open")
                        .values(status="declined", closed_at=at, closed_reason="declined")).rowcount
    s.commit()
    ledger.record(r.extensyv_id, "signature_declined", user_id, {
        "request_id": r.id, "signature_id": sig.id, "body_hash": r.body_hash, "seal": sig.seal,
        "reason": crypto.seal(user_id, reason)})
    if claimed:
        m = followups.get_extensyv(s, r.extensyv_id)
        followups.tell(s, m, [m.owner_id], f"Declined: {r.title}", f"A signer declined to sign \"{r.title}\".")
    followups.changed("signature", r.id, r.extensyv_id, r.flow_step_id, event="declined")
    return sig
def _evidence(r: SignatureRequest, rows: dict[str, Signature]) -> str:
    return followups.digest({"request": r.id, "body_hash": r.body_hash,
                             "seals": [rows[x["user_id"]].seal for x in r.signers if x["user_id"] in rows]})
def _complete_if_done(s: Session, request_id: str) -> None:
    r = _get(s, request_id)
    rows = _rows(s, r.id)
    if r.status != "open" or not all(rows.get(x["user_id"]) and rows[x["user_id"]].action == "signed" for x in r.signers):
        return
    evidence = _evidence(r, rows)
    claimed = s.execute(update(SignatureRequest).where(SignatureRequest.id == r.id, SignatureRequest.status == "open")
                        .values(status="completed", closed_at=utcnow(), closed_reason="signed",
                                evidence_hash=evidence)).rowcount
    s.commit()
    if not claimed:
        return
    ledger.record(r.extensyv_id, "signature_request_completed", "system", {
        "request_id": r.id, "body_hash": r.body_hash, "evidence_hash": evidence,
        "signers": [x["user_id"] for x in r.signers]})
    m = followups.get_extensyv(s, r.extensyv_id)
    followups.tell(s, m, [m.owner_id], f"Signed by everyone: {r.title}", f"Every signer has signed \"{r.title}\".")
    from . import webhooks
    webhooks.emit(r.org_id, "signature_completed", "Signatures complete", "A document was signed by everyone.",
                  f"/extensyvs/{r.extensyv_id}/followups", {"extensyv_id": r.extensyv_id, "request_id": r.id})
def cancel(s: Session, request_id: str, actor_id: str) -> SignatureRequest:
    r = _get(s, request_id)
    if actor_id != "system" and actor_id != s.get(Extensyv, r.extensyv_id).owner_id:
        raise AuthorityError(actor_id, "cancel_signature_request", "only the owner can cancel a request")
    if r.status != "open":
        raise Conflict(f"This request is {r.status}")
    r.status, r.closed_at, r.closed_reason = "cancelled", utcnow(), "cancelled"
    s.add(r)
    s.commit()
    ledger.record(r.extensyv_id, "signature_request_cancelled", actor_id, {"request_id": r.id})
    followups.changed("signature", r.id, r.extensyv_id, r.flow_step_id, event="cancelled")
    return r
def expire(request_id: str) -> bool:
    with session_scope() as s:
        claimed = s.execute(update(SignatureRequest).where(SignatureRequest.id == request_id, SignatureRequest.status == "open")
                            .values(status="expired", closed_at=utcnow(), closed_reason="deadline")).rowcount
        s.commit()
        r = _get(s, request_id)
    if claimed:
        ledger.record(r.extensyv_id, "signature_request_expired", "system", {"request_id": r.id})
        followups.changed("signature", r.id, r.extensyv_id, r.flow_step_id, event="expired")
    return bool(claimed)
def expire_due(now: datetime | None = None) -> int:
    now = to_utc(now or utcnow())
    with session_scope() as s:
        due = list(s.exec(select(SignatureRequest.id).where(SignatureRequest.status == "open",
                                                            SignatureRequest.due_at.is_not(None),
                                                            SignatureRequest.due_at <= now)).all())
    return sum(1 for rid in due if expire(rid))
# ----------------------------------------------------------------------------------------------- verifying
def verify(s: Session, request_id: str) -> dict[str, Any]:
    """Recompute everything that can be recomputed. `ok` is true only when the text still hashes to the recorded hash, every
    seal matches, every signature in the ledger has its row and every row has its ledger event."""
    r = _get(s, request_id)
    rows = _rows(s, r.id)
    events = [e for e in ledger.list_events(s, r.extensyv_id)
              if e.event_type in ("signature_signed", "signature_declined") and e.payload.get("request_id") == r.id]
    in_ledger = {e.actor_id: e.payload for e in events}
    nm = followups.names(s, [x["user_id"] for x in r.signers])
    body_ok = followups.text_hash(r.body) == r.body_hash
    checks = []
    for x in r.signers:
        row = rows.get(x["user_id"])
        led = in_ledger.get(x["user_id"])
        if row is None and led is None:
            continue
        seal_ok = bool(row) and crypto.keyring().check_mac(
            f"signature|{r.id}|{row.user_id}|{row.action}|{row.body_hash}|{normalize_name(row.typed_name)}|{iso(row.signed_at)}",
            row.seal) and row.body_hash == r.body_hash
        checks.append({"user_id": x["user_id"], "name": nm.get(x["user_id"]), "action": row.action if row else None,
                       "seal_ok": seal_ok, "in_ledger": led is not None, "row_present": row is not None,
                       "ledger_matches": bool(row and led and led.get("seal") == row.seal and led.get("body_hash") == row.body_hash)})
    evidence_ok = r.status != "completed" or _evidence(r, rows) == r.evidence_hash
    ok = body_ok and evidence_ok and all(c["seal_ok"] and c["ledger_matches"] for c in checks)
    return {"request_id": r.id, "ok": ok, "body_ok": body_ok, "evidence_ok": evidence_ok, "status": r.status,
            "body_hash": r.body_hash, "evidence_hash": r.evidence_hash or None, "signatures": checks,
            "reason": None if ok else "body_changed" if not body_ok else "evidence_mismatch" if not evidence_ok
            else "signature_mismatch"}
# ----------------------------------------------------------------------------------------------- reading
def out(s: Session, r: SignatureRequest, viewer_id: str) -> dict[str, Any]:
    rows = _rows(s, r.id)
    nm = followups.names(s, [x["user_id"] for x in r.signers] + [r.created_by])
    signers = []
    for x in r.signers:
        row = rows.get(x["user_id"])
        ok, waits = _turn(r, rows, x["user_id"])
        state = row.action if row else ("pending" if ok else "queued")
        signers.append({"user_id": x["user_id"], "name": nm.get(x["user_id"], x["user_id"]), "role": x["role"],
                        "state": state, "at": iso(row.signed_at) if row else None,
                        "typed_name": row.typed_name if row and row.action == "signed" else None,
                        "seal": row.seal[-12:] if row else None,
                        "reason": row.reason if row and row.action == "declined" else None})
    mine = next((x for x in signers if x["user_id"] == viewer_id), None)
    can_sign = bool(mine and mine["state"] == "pending" and r.status == "open")
    return {"id": r.id, "extensyv_id": r.extensyv_id, "flow_step_id": r.flow_step_id, "title": r.title, "body": r.body,
            "body_hash": r.body_hash, "source": r.source, "ordered": r.ordered, "status": r.status,
            "due_at": iso(r.due_at), "created_by": r.created_by, "created_by_name": nm.get(r.created_by),
            "created_at": iso(r.created_at), "closed_at": iso(r.closed_at), "closed_reason": r.closed_reason,
            "evidence_hash": r.evidence_hash or None, "signers": signers, "is_signer": mine is not None,
            "can_sign": can_sign, "my_state": mine["state"] if mine else None,
            "signed": sum(1 for x in signers if x["state"] == "signed")}
def list_for(s: Session, extensyv_id: str) -> list[SignatureRequest]:
    return list(s.exec(select(SignatureRequest).where(SignatureRequest.extensyv_id == extensyv_id)
                       .order_by(SignatureRequest.created_at)).all())
def waiting_for(s: Session, org_id: str, user_id: str) -> list[SignatureRequest]:
    out_: list[SignatureRequest] = []
    for r in s.exec(select(SignatureRequest).where(SignatureRequest.org_id == org_id, SignatureRequest.status == "open")).all():
        if user_id in {x["user_id"] for x in r.signers} and user_id not in _rows(s, r.id):
            out_.append(r)
    return out_
