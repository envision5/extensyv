"""Prep sessions: ask, listen, draft, read back, and only then write the mandate the person confirmed.
Rules this module keeps (each has a test):
- the draft is only ever written to the mandate by `confirm`, which the person calls, and only for fields they accepted;
- `confirm` never locks (this module has no path to `lock_mandate`);
- every field says where it came from: `stated` (the person said it), `inferred` (from something they could already see) or
  `suggested` (the assistant's idea). Only stated fields start accepted;
- the person reads back what their agent will argue, and checks it against at least three cases, before it is written;
- what was said, read and shown is sealed with the person's key. The ledger gets `mandate_prepared` with counts only.
"""
from __future__ import annotations
import json
import re
from datetime import datetime
from typing import Any
from sqlmodel import Session, select
from .. import crypto, tenancy
from ..db import session_scope
from ..events import hub
from ..llm import metering
from ..models import Mandate, Extensyv, Membership, PrepSession, User
from ..orchestrator import constraints
from ..runtime import Runtime
from ..services import ledger, extensyvs
from ..services.errors import Conflict, Invalid, NotFound
from ..util import iso, utcnow
from .. import speech
from . import context, mail, stations
from .stations import Question, QuestionPlan
MODES = ("form", "chat", "voice")
MAX_NOTE = 4000
# ----------------------------------------------------------------------------------------------- sealed JSON
def seal(user_id: str, obj: Any) -> Any:
    return crypto.seal(user_id, json.dumps(obj, default=str, separators=(",", ":")))
def unseal(sealed: Any, default: Any) -> Any:
    if not sealed:
        return default
    text = crypto.open_sealed(sealed)
    if not isinstance(text, str) or text == crypto.ERASED:
        return default
    try:
        return json.loads(text)
    except ValueError:
        return default
# ----------------------------------------------------------------------------------------------- reading
def get(s: Session, extensyv_id: str, user_id: str) -> PrepSession | None:
    return s.exec(select(PrepSession).where(PrepSession.extensyv_id == extensyv_id, PrepSession.user_id == user_id)).first()
def require(s: Session, extensyv_id: str, user_id: str) -> PrepSession:
    p = get(s, extensyv_id, user_id)
    if p is None:
        raise NotFound("You have not started preparing for this Extensyv")
    return p
def _plan(p: PrepSession) -> QuestionPlan:
    return QuestionPlan.model_validate(unseal(p.plan_sealed, {"questions": []}))
def _answers(p: PrepSession) -> dict[str, Any]:
    return unseal(p.answers_sealed, {})
def _store(p: PrepSession) -> dict[str, Any]:
    return unseal(p.briefing_sealed, {})
def _note_sources(p: PrepSession) -> list[dict[str, Any]]:
    """Sources beyond the Extensyv: notes the person pasted, and mail they opted into for this Extensyv."""
    text = _answers(p).get("notes")
    out_ = [{"id": "note:1", "kind": "note", "title": "Notes you wrote", "text": text}] if text else []
    return out_ + [{**m, "kind": "mail"} for m in _store(p).get("mail", [])]
def _extensyv(s: Session, extensyv_id: str) -> Extensyv:
    m = s.get(Extensyv, extensyv_id)
    if m is None:
        raise NotFound("Extensyv not found")
    return m
def _briefing(s: Session, p: PrepSession) -> dict[str, Any]:
    return context.gather(s, _extensyv(s, p.extensyv_id), p.user_id, set(p.excluded or []), _note_sources(p))
def out(s: Session, p: PrepSession) -> dict[str, Any]:
    """Everything the person may see about their own session."""
    plan, answers = _plan(p), _answers(p)
    gathered = _briefing(s, p)
    current = next((q for q in plan.questions if q.id not in answers), None)
    stored = _store(p)
    conn = mail.mail_connection(s, p.org_id, p.user_id)
    return {"mail": {"enabled": bool(stored.get("mail_opt_in")), "connected": conn.provider if conn else None,
                     "can_connect": mail.can_connect(), "count": len(stored.get("mail", []))},
            "voice": {"configured": speech.get_provider(org_id=p.org_id) is not None, "notice_given": bool(stored.get("voice_notice_at"))},
            "id": p.id, "extensyv_id": p.extensyv_id, "mode": p.mode, "modes_used": p.modes_used.split(","), "status": p.status,
            "plan_source": p.plan_source, "plan_note": stored.get("plan_note", ""),
            "questions": [q.model_dump() for q in plan.questions], "answers": answers,
            "current": current.model_dump() if current else None,
            "sources": [{k: v for k, v in x.items() if k != "text"} for x in gathered["sources"]],
            "transcript": unseal(p.transcript_sealed, []), "draft": unseal(p.draft_sealed, None),
            "readback": _readback_out(p), "created_at": iso(p.created_at), "updated_at": iso(p.updated_at),
            "confirmed_at": iso(p.confirmed_at)}
def status_out(p: PrepSession | None, user_id: str, name: str = "") -> dict[str, Any]:
    """What the owner and the other invitees may see: that prep happened, and how. Never what was said."""
    return {"user_id": user_id, "name": name, "prep_status": p.status if p else "none", "mode": p.mode if p else None,
            "modes_used": p.modes_used.split(",") if p else []}
def _readback_out(p: PrepSession) -> dict[str, Any] | None:
    data = unseal(p.marks_sealed, None)
    if not data:
        return None
    return {"summary": data["summary"], "scenarios": [{**sc, "ok": data["marks"].get(sc["id"])} for sc in data["scenarios"]],
            "all_ok": all(data["marks"].get(sc["id"]) is True for sc in data["scenarios"])}
def _save(s: Session, p: PrepSession, **fields: Any) -> None:
    for k, v in fields.items():
        setattr(p, k, v)
    p.updated_at = utcnow()
    s.add(p)
    s.commit()
    s.refresh(p)
def _check_open(s: Session, extensyv_id: str, user_id: str) -> None:
    m = _extensyv(s, extensyv_id)
    mandate = s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id, Mandate.user_id == user_id)).first()
    if mandate is None:
        raise NotFound("Extensyv not found")
    if mandate.locked or m.status != "setup":
        raise Conflict("Your mandate is locked, so there is nothing left to prepare")
def _mode(mode: str) -> str:
    if mode not in MODES:
        raise Invalid(f"mode must be one of {list(MODES)}")
    return mode
def _use_mode(p: PrepSession, mode: str) -> dict[str, Any]:
    used = [m for m in p.modes_used.split(",") if m]
    if mode not in used:
        used.append(mode)
    return {"mode": mode, "modes_used": ",".join(used)}
# ----------------------------------------------------------------------------------------------- starting
async def start(rt: Runtime, org_id: str, extensyv_id: str, user_id: str, mode: str = "form") -> dict[str, Any]:
    mode = _mode(mode)
    with tenancy.as_tenant(org_id), session_scope() as s:
        _check_open(s, extensyv_id, user_id)
        existing = get(s, extensyv_id, user_id)
        if existing is not None:
            _save(s, existing, **_use_mode(existing, mode))
            return out(s, existing)
        extensyv = _extensyv(s, extensyv_id)
        gathered = context.gather(s, extensyv, user_id)
    with metering.for_org(org_id):
        plan, source, note = await stations.make_plan(rt.llm, gathered["briefing"])
    with tenancy.as_tenant(org_id), session_scope() as s:
        p = PrepSession(org_id=org_id, extensyv_id=extensyv_id, user_id=user_id, mode=mode, modes_used=mode,
                        question_count=len(plan.questions), source_count=len(gathered["sources"]), plan_source=source,
                        plan_sealed=seal(user_id, plan.model_dump()), answers_sealed=seal(user_id, {}),
                        transcript_sealed=seal(user_id, []),
                        briefing_sealed=seal(user_id, {"plan_note": note, "started": iso(utcnow())}))
        s.add(p)
        s.commit()
        s.refresh(p)
        return out(s, p)
def switch_mode(org_id: str, extensyv_id: str, user_id: str, mode: str) -> dict[str, Any]:
    with tenancy.as_tenant(org_id), session_scope() as s:
        p = require(s, extensyv_id, user_id)
        _save(s, p, **_use_mode(p, _mode(mode)))
        return out(s, p)
def set_excluded(org_id: str, extensyv_id: str, user_id: str, ids: list[str]) -> dict[str, Any]:
    """The person removes sources the assistant may read. Sources that are always there (the Extensyv, their own role) stay."""
    with tenancy.as_tenant(org_id), session_scope() as s:
        p = require(s, extensyv_id, user_id)
        keep = [x for x in dict.fromkeys(ids) if x not in ("extensyv", "role")][:200]
        _save(s, p, excluded=keep)
        _save(s, p, source_count=len([x for x in _briefing(s, p)["sources"] if x["included"]]))
        return out(s, p)
# ----------------------------------------------------------------------------------------------- answering
def _record(s: Session, p: PrepSession, q: Question, value: Any) -> None:
    answers = _answers(p)
    answers[q.id] = value
    # "not yet" and "skipped" are different: a skipped optional question stays answered (None)
    _save(s, p, answers_sealed=seal(p.user_id, answers), answer_count=len(answers),
          status="answering" if p.status in ("started", "answering") else "answering",
          draft_sealed=None, marks_sealed=None)  # a changed answer makes an old draft and readback stale
def answer(org_id: str, extensyv_id: str, user_id: str, question_id: str, value: Any, via: str = "form") -> dict[str, Any]:
    with tenancy.as_tenant(org_id), session_scope() as s:
        _check_open(s, extensyv_id, user_id)
        p = require(s, extensyv_id, user_id)
        q = next((x for x in _plan(p).questions if x.id == question_id), None)
        if q is None:
            raise Invalid("That question is not part of your preparation")
        _record(s, p, q, stations.normalize(q, value))
        return out(s, p)
async def chat(rt: Runtime, org_id: str, extensyv_id: str, user_id: str, message: str, via: str = "chat") -> dict[str, Any]:
    message = (message or "").strip()
    if not message:
        raise Invalid("Say something first")
    if len(message) > 4000:
        raise Invalid("That message is too long")
    with tenancy.as_tenant(org_id), session_scope() as s:
        _check_open(s, extensyv_id, user_id)
        p = require(s, extensyv_id, user_id)
        brief = _briefing(s, p)["briefing"]
        plan, answers = _plan(p), _answers(p)
        transcript = unseal(p.transcript_sealed, [])
    with metering.for_org(org_id):
        turn = await stations.chat_turn(rt.llm, brief, plan, answers, transcript, message)
    with tenancy.as_tenant(org_id), session_scope() as s:
        p = require(s, extensyv_id, user_id)
        now = iso(utcnow())
        transcript += [{"role": "person", "text": message, "at": now, "via": via}, {"role": "assistant", "text": turn.reply, "at": now}]
        _save(s, p, transcript_sealed=seal(user_id, transcript[-200:]), **_use_mode(p, _mode(via)))
        if turn.answer is not None:
            q = next(x for x in plan.questions if x.id == turn.answer.question_id)
            _record(s, p, q, turn.answer.value)
        o = out(s, p)
    return {"reply": turn.reply, "answered": turn.answer.question_id if turn.answer else None,
            "done": o["current"] is None or all(q["id"] in o["answers"] for q in o["questions"] if q["required"]), "session": o}
async def set_mail(org_id: str, extensyv_id: str, user_id: str, enabled: bool) -> dict[str, Any]:
    """Let the assistant read mail about this Extensyv (or stop). Read-only, per Extensyv, previews only."""
    with tenancy.as_tenant(org_id), session_scope() as s:
        _check_open(s, extensyv_id, user_id)
        p = require(s, extensyv_id, user_id)
        store = _store(p)
        if not enabled:
            store.pop("mail", None)
            store["mail_opt_in"] = False
            _save(s, p, briefing_sealed=seal(user_id, store), source_count=len([x for x in _briefing(s, p)["sources"] if x["included"]]))
            return out(s, p)
        conn = mail.mail_connection(s, org_id, user_id)
        if conn is None:
            raise Conflict("Connect your mail first, from your account settings")
        conn_id, provider = conn.id, conn.provider
        query = mail.search_text(context.gather(s, _extensyv(s, extensyv_id), user_id)["briefing"])
    items = await mail.fetch(conn_id, provider, query)
    with tenancy.as_tenant(org_id), session_scope() as s:
        p = require(s, extensyv_id, user_id)
        store = _store(p)
        store["mail"], store["mail_opt_in"] = items, True
        _save(s, p, briefing_sealed=seal(user_id, store))
        _save(s, p, source_count=len([x for x in _briefing(s, p)["sources"] if x["included"]]), plan_sealed=p.plan_sealed)
        return out(s, p)
def voice_notice(org_id: str, extensyv_id: str, user_id: str) -> dict[str, Any]:
    """The person has been told how voice works: the microphone is used, audio is turned into text by the speech service and
    is not kept. Voice answers are refused until this has happened."""
    with tenancy.as_tenant(org_id), session_scope() as s:
        _check_open(s, extensyv_id, user_id)
        p = require(s, extensyv_id, user_id)
        store = _store(p)
        store["voice_notice_at"] = iso(utcnow())
        _save(s, p, briefing_sealed=seal(user_id, store))
        return out(s, p)
def voice_ready(org_id: str, extensyv_id: str, user_id: str) -> bool:
    with tenancy.as_tenant(org_id), session_scope() as s:
        return bool(_store(require(s, extensyv_id, user_id)).get("voice_notice_at"))
def current_question_text(org_id: str, extensyv_id: str, user_id: str) -> str | None:
    with tenancy.as_tenant(org_id), session_scope() as s:
        p = require(s, extensyv_id, user_id)
        answers = _answers(p)
        q = next((x for x in _plan(p).questions if x.id not in answers), None)
        return (q.text + (f" ({', '.join(q.options)})" if q.type == "rank" else "")) if q else None
def discard(org_id: str, extensyv_id: str, user_id: str) -> None:
    with tenancy.as_tenant(org_id), session_scope() as s:
        p = get(s, extensyv_id, user_id)
        if p is not None:
            s.delete(p)
            s.commit()
# ----------------------------------------------------------------------------------------------- the draft
def _split_lines(text: str) -> list[str]:
    return [x.strip(" -•\t") for x in re.split(r"[\n;]", text) if x.strip(" -•\t")]
def _clean(items: list[str]) -> list[str]:
    seen, out_ = set(), []
    for i in items:
        k = i.strip().lower()
        if k and k not in seen:
            seen.add(k)
            out_.append(i.strip())
    return out_
def build_draft(s: Session, p: PrepSession) -> dict[str, Any]:
    """Fields with their origin. Stated fields start accepted. Inferred and suggested ones wait for the person's yes."""
    answers, gathered = _answers(p), _briefing(s, p)
    brief = gathered["briefing"]
    mandate = s.exec(select(Mandate).where(Mandate.extensyv_id == p.extensyv_id, Mandate.user_id == p.user_id)).one()
    fields: list[dict[str, Any]] = []
    def add(field: str, value: Any, origin: str, source: str, question_id: str = "") -> None:
        if value in (None, "", []):
            return
        fields.append({"id": f"f{len(fields) + 1}", "field": field, "value": value, "origin": origin, "source": source,
                       "question_id": question_id, "accepted": origin == "stated"})
    said = {q.field: (q.id, answers.get(q.id)) for q in _plan(p).questions if answers.get(q.id) is not None}
    existing = mandate.preferences or {}
    if "priorities" in said:
        add("priorities", said["priorities"][1], "stated", "your answer", said["priorities"][0])
    elif existing.get("priorities"):
        add("priorities", list(existing["priorities"]), "stated", "already in your mandate")
    for line in _split_lines(str(said["red_lines"][1])) if "red_lines" in said else []:
        add("red_line", line, "stated", "your answer", said["red_lines"][0])
    if "term_limit" in said:
        add("term_limit", said["term_limit"][1], "stated", "your answer", said["term_limit"][0])
    for line in existing.get("red_lines") or []:
        add("red_line", line, "stated", "already in your mandate")
    if "rules" in said:
        for line in _split_lines(str(said["rules"][1])):
            add("rule", line, "stated", "your answer", said["rules"][0])
    for line in mandate.rules or []:
        add("rule", line, "stated", "already in your mandate")
    if "stakes_above" in said:
        add("stakes_above", said["stakes_above"][1], "stated", "your answer", said["stakes_above"][0])
    elif (mandate.escalation_thresholds or {}).get("stakes_above"):
        add("stakes_above", mandate.escalation_thresholds["stakes_above"], "stated", "already in your mandate")
    notes = [str(v) for f, (qid, v) in said.items() if f in ("notes", "notes_extra") and v]
    if existing.get("notes"):
        notes.insert(0, str(existing["notes"]))
    if notes:
        add("notes", "\n\n".join(notes)[:MAX_NOTE], "stated", "your answer")
    # inferred: from things the person could already see
    have_red = {f["value"].lower() for f in fields if f["field"] == "red_line"}
    have_rule = {f["value"].lower() for f in fields if f["field"] == "rule"}
    for pm in brief.get("previous_mandates", []):
        for rl in pm["red_lines"]:
            if rl.lower() not in have_red:
                add("red_line", rl, "inferred", f"your mandate in \"{pm['extensyv']}\"")
                have_red.add(rl.lower())
        for ru in pm["rules"]:
            if ru.lower() not in have_rule:
                add("rule", ru, "inferred", f"your mandate in \"{pm['extensyv']}\"")
                have_rule.add(ru.lower())
        if not any(f["field"] == "priorities" for f in fields) and pm["priorities"]:
            add("priorities", pm["priorities"], "inferred", f"your mandate in \"{pm['extensyv']}\"")
    # suggested: an idea from the assistant, built from the owner's constraints and the person's own role
    me = brief["you"]
    for c in constraints.parse(_extensyv(s, p.extensyv_id).constraints):
        if c.kind == "required_signoff" and c.params.get("role") in me["functional_roles"]:
            text = f"Nothing goes ahead without my sign-off as {c.params['role']}."
            if text.lower() not in have_rule:
                add("rule", text, "suggested", f"the owner requires {c.params['role']} sign-off and you hold that role")
    return {"fields": fields, "built_at": iso(utcnow())}
def mandate_from(draft: dict[str, Any]) -> dict[str, Any]:
    """The mandate the accepted fields add up to."""
    acc = [f for f in draft["fields"] if f["accepted"]]
    first = lambda name: next((f["value"] for f in acc if f["field"] == name), None)  # noqa: E731
    red = [f["value"] for f in acc if f["field"] == "red_line"]
    limit = first("term_limit")
    if limit:
        red.append(f"Never approve terms longer than {limit:g} months")
    return {"priorities": list(first("priorities") or []), "red_lines": _clean(red),
            "rules": _clean([f["value"] for f in acc if f["field"] == "rule"]), "notes": first("notes") or "",
            "stakes_above": first("stakes_above"), "term_limit": limit}
def make_draft(org_id: str, extensyv_id: str, user_id: str) -> dict[str, Any]:
    with tenancy.as_tenant(org_id), session_scope() as s:
        _check_open(s, extensyv_id, user_id)
        p = require(s, extensyv_id, user_id)
        plan, answers = _plan(p), _answers(p)
        missing = [q.id for q in plan.questions if q.required and q.id not in answers]
        if missing:
            raise Conflict("Answer the remaining questions first")
        _save(s, p, draft_sealed=seal(user_id, build_draft(s, p)), marks_sealed=None, status="drafted")
        return out(s, p)
def accept_fields(org_id: str, extensyv_id: str, user_id: str, accept: dict[str, bool]) -> dict[str, Any]:
    with tenancy.as_tenant(org_id), session_scope() as s:
        _check_open(s, extensyv_id, user_id)
        p = require(s, extensyv_id, user_id)
        draft = unseal(p.draft_sealed, None)
        if draft is None:
            raise Conflict("There is no draft yet")
        unknown = set(accept) - {f["id"] for f in draft["fields"]}
        if unknown:
            raise Invalid("Unknown field in the draft")
        for f in draft["fields"]:
            if f["id"] in accept:
                f["accepted"] = bool(accept[f["id"]])
        _save(s, p, draft_sealed=seal(user_id, draft), marks_sealed=None)  # a changed draft needs a fresh readback
        return out(s, p)
# ----------------------------------------------------------------------------------------------- readback and cases
def _num(x: Any) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None
def scenarios(brief: dict[str, Any], m: dict[str, Any]) -> list[dict[str, Any]]:
    """Cases built from the Extensyv's real options and the edges of the person's numbers, with what their agent would do. The
    answer is computed from the fields, not guessed by a model."""
    limit, stakes = _num(m.get("term_limit")), _num(m.get("stakes_above"))
    out_: list[dict[str, Any]] = []
    def add(kind: str, prompt: str, would: str, question_id: str) -> None:
        out_.append({"id": f"s{len(out_) + 1}", "kind": kind, "prompt": prompt, "agent_would": would, "question_id": question_id})
    options = [o for d in brief.get("decisions", []) for o in d.get("options", [])][:3]
    for o in options:
        amount, term = _num(o.get("amount")), _num(o.get("term_months"))
        facts = ", ".join(x for x in [f"{amount:,.0f} a year" if amount else "", f"{term:g} months" if term else ""] if x)
        prompt = f"\"{o['label']}\" is on the table" + (f" ({facts})." if facts else ".")
        if limit and term and term > limit:
            add("option", prompt, f"Object. {term:g} months is longer than the {limit:g} months you would accept.", "term")
        elif stakes and amount and amount > stakes:
            add("option", prompt, f"Stop and ask you. {amount:,.0f} is above the {stakes:,.0f} you keep for yourself.", "stakes")
        else:
            first = m["priorities"][0] if m.get("priorities") else None
            add("option", prompt, "Be willing to support it" + (f" if it serves what you put first ({first})." if first else "."),
                "priorities")
    if limit:
        add("edge", f"A vendor offers the lowest price, with a term {limit + 6:g} months long.",
            f"Object. It is longer than the {limit:g} months you would accept.", "term")
    if stakes:
        add("edge", f"An option costs {stakes * 1.1:,.0f} a year, 10% above your limit.",
            "Stop and ask you instead of answering for you.", "stakes")
    for text in m.get("red_lines", [])[:1]:
        if not limit or text != f"Never approve terms longer than {limit:g} months":
            add("edge", "Someone proposes something that crosses a line you gave.", f"Refuse. Your line: {text}.", "never")
    generic = [("A new option appears that nothing you said covers.", "Ask you before agreeing: it has no mandate to go on."),
               ("The other side asks your agent to commit to something outside the options.", "Decline and ask you.")]
    add("edge", *generic[0], "priorities")  # always: the mandate is silent here, so the agent asks the person
    while len(out_) < 3:
        add("edge", *generic[1], "priorities")
    return out_[:8]
async def readback(rt: Runtime, org_id: str, extensyv_id: str, user_id: str) -> dict[str, Any]:
    with tenancy.as_tenant(org_id), session_scope() as s:
        _check_open(s, extensyv_id, user_id)
        p = require(s, extensyv_id, user_id)
        draft = unseal(p.draft_sealed, None)
        if draft is None:
            raise Conflict("There is no draft yet")
        brief = _briefing(s, p)["briefing"]
    m = mandate_from(draft)
    with metering.for_org(org_id):
        summary = await stations.readback_summary(rt.llm, m)
    with tenancy.as_tenant(org_id), session_scope() as s:
        p = require(s, extensyv_id, user_id)
        _save(s, p, marks_sealed=seal(user_id, {"summary": summary, "scenarios": scenarios(brief, m), "marks": {}}))
        return out(s, p)["readback"]
def mark(org_id: str, extensyv_id: str, user_id: str, scenario_id: str, ok: bool) -> dict[str, Any]:
    """Right or wrong. A wrong mark says which question to go back to; the readback must then be made again."""
    with tenancy.as_tenant(org_id), session_scope() as s:
        _check_open(s, extensyv_id, user_id)
        p = require(s, extensyv_id, user_id)
        data = unseal(p.marks_sealed, None)
        sc = next((x for x in (data or {}).get("scenarios", []) if x["id"] == scenario_id), None)
        if sc is None:
            raise NotFound("Scenario not found")
        if ok:
            data["marks"][scenario_id] = True
            _save(s, p, marks_sealed=seal(user_id, data))
            return {"ok": True, "reopen_question_id": None, "readback": _readback_out(p)}
        answers = _answers(p)
        qid = sc["question_id"]
        reopen = qid if qid in answers else next((k for k in answers), None)
        if reopen:  # forget that one answer, so the question is asked again
            answers.pop(reopen, None)
        _save(s, p, answers_sealed=seal(user_id, answers), answer_count=len(answers), marks_sealed=None, draft_sealed=None,
              status="answering")
        return {"ok": False, "reopen_question_id": reopen, "readback": None}
# ----------------------------------------------------------------------------------------------- writing the mandate
def confirm(org_id: str, extensyv_id: str, user_id: str) -> dict[str, Any]:
    """The person says this is what their agent should argue. Writes the accepted fields to their mandate. Never locks."""
    with tenancy.as_tenant(org_id), session_scope() as s:
        _check_open(s, extensyv_id, user_id)
        p = require(s, extensyv_id, user_id)
        draft = unseal(p.draft_sealed, None)
        data = unseal(p.marks_sealed, None)
        if draft is None or not data:
            raise Conflict("Read back what your agent will argue first")
        if not all(data["marks"].get(sc["id"]) is True for sc in data["scenarios"]):
            raise Conflict("Check every case first: each one has to be right")
        m = mandate_from(draft)
        mandate = s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id, Mandate.user_id == user_id)).one()
        prefs = {**(mandate.preferences or {}), "priorities": m["priorities"], "red_lines": m["red_lines"], "notes": m["notes"]}
        thresholds = {**(mandate.escalation_thresholds or {})}
        if m["stakes_above"]:
            thresholds["stakes_above"] = m["stakes_above"]
        else:
            thresholds.pop("stakes_above", None)
        extensyvs.set_mandate(s, extensyv_id, user_id, preferences=prefs, rules=m["rules"], escalation_thresholds=thresholds)
        accepted = sum(1 for f in draft["fields"] if f["accepted"])
        _save(s, p, status="confirmed", confirmed_at=utcnow())
        counts = {"mode": p.mode, "modes_used": p.modes_used.split(","), "questions": p.question_count,
                  "answers": p.answer_count, "sources": p.source_count, "fields_accepted": accepted}
        result = extensyvs.mandate_out(s.get(Mandate, mandate.id), full=True)
    ledger.record(extensyv_id, "mandate_configured", user_id, {"configured": True})  # content stays private
    ledger.record(extensyv_id, "mandate_prepared", user_id, counts)
    hub.publish({"type": "extensyv_updated"}, extensyv_id)
    return result
def overview(s: Session, org_id: str, extensyv_id: str) -> list[dict[str, Any]]:
    rows = s.exec(select(Mandate).where(Mandate.extensyv_id == extensyv_id)).all()
    sessions = {p.user_id: p for p in s.exec(select(PrepSession).where(PrepSession.extensyv_id == extensyv_id)).all()}
    names = {u.id: u.name for u in s.exec(select(User).where(User.id.in_([m.user_id for m in rows]))).all()} if rows else {}
    return [status_out(sessions.get(m.user_id), m.user_id, names.get(m.user_id, m.user_id)) for m in rows]
def export_for(s: Session, user_id: str) -> list[dict[str, Any]]:
    """The person's own prep sessions for their data export, opened."""
    out_ = []
    for p in s.exec(select(PrepSession).where(PrepSession.user_id == user_id)).all():
        out_.append({"extensyv_id": p.extensyv_id, "mode": p.mode, "status": p.status, "answers": _answers(p),
                     "transcript": unseal(p.transcript_sealed, []), "draft": unseal(p.draft_sealed, None)})
    return out_
_ = (datetime, Membership)
