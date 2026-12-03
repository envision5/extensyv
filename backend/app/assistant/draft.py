"""The setup assistant: a few words become a draft Extensyv that the owner reviews. It creates nothing.

Everything the model returns is checked here, in code, before the owner sees it:
- only members of the organization can be invited (by id, never invented),
- a constraint is kept only if it quotes the owner's own words and its numbers are in that quote ("never invent a limit"),
- a conversation about a person (1:1, feedback, pay, discipline, conflict) is always `conversation_prep` with no decisions and a
  recommendation to talk live, whatever the model said,
- a format whose inputs do not validate falls back to `decision`, and the owner is told.
When the model is not available the owner gets the offline draft and is told that too. Nothing is hidden.
"""
from __future__ import annotations
import json
import re
from collections import Counter
from datetime import datetime
from typing import Any
from pydantic import BaseModel, Field
from sqlmodel import Session, select
from ..agents.base import load_prompt
from ..models import Membership, User
from ..orchestrator import constraints as cons
from ..services import formats
from ..services.errors import Invalid
MAX_INTENT = 6000
MAX_THREAD = 20000
SUGGESTABLE = ("max_amount", "max_term_months", "approval_above", "required_signoff", "rule")
DECISION_TYPES = ("vote", "approval", "prioritization", "resource", "other")
LEVELS = ("decider", "consulted", "informed")
# ----------------------------------------------------------------------------------------------- what the model returns
class DraftOption(BaseModel):
    label: str = Field(min_length=1, max_length=120)
    detail: str = Field(default="", max_length=1000)
    amount: float | None = Field(default=None, ge=0)  # per year
    term_months: int | None = Field(default=None, ge=0, le=1200)
class DraftDecision(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    decision_type: str = "other"
    options: list[DraftOption] = Field(default_factory=list, max_length=12)
class SuggestedConstraint(BaseModel):
    kind: str
    params: dict[str, Any] = Field(default_factory=dict)
    label: str = Field(default="", max_length=300)
    quote: str = Field(default="", max_length=600)  # the owner's own words, verbatim
    reason: str = Field(default="", max_length=600)
class DraftInvitee(BaseModel):
    user_id: str = Field(max_length=100)
    authority_level: str = "consulted"
class ExtensyvDraft(BaseModel):
    title: str = Field(default="", max_length=200)
    objective: str = Field(default="", max_length=2000)
    agenda: list[str] = Field(default_factory=list, max_length=20)
    format: str = "decision"
    format_config: dict[str, Any] = Field(default_factory=dict)
    duration_minutes: int = Field(default=30, ge=1, le=480)
    decisions: list[DraftDecision] = Field(default_factory=list, max_length=10)
    suggested_constraints: list[SuggestedConstraint] = Field(default_factory=list, max_length=12)
    invitees: list[DraftInvitee] = Field(default_factory=list, max_length=60)
    unmatched: list[str] = Field(default_factory=list, max_length=60)
    live_recommended: bool = False
    live_reason: str = Field(default="", max_length=500)
    notes: list[str] = Field(default_factory=list, max_length=12)
# ----------------------------------------------------------------------------------------------- reading the owner's words
RELATIONAL = re.compile(
    r"(\b1\s?[:\-]\s?1\b|\bone[- ]on[- ]one\b|\b1 on 1\b|\bperformance (?:review|issue|problem|conversation|plan)\b|"
    r"\b(?:negative|difficult|critical|harsh|performance) feedback\b|\bfeedback (?:conversation|session)\b|\bsalary\b|"
    r"\bpay (?:raise|rise|cut|review)\b|\bpromotion\b|\bdemotion\b|\bdisciplin\w+|\breprimand\w*|\bfiring\b|"
    r"\bfire (?:him|her|them)\b|\blay[- ]?offs?\b|\blaid off\b|\blet (?:him|her|them) go\b|\bgrievance\b|\bharass\w+|"
    r"\b(?:team |personal )?conflict (?:between|with)\b|\bmediation\b|\bimprovement plan\b|"
    r"\buno a uno\b|\b1 a 1\b|\bevaluaci[oó]n de desempe[ñn]o\b|\bsueldo\b|\bsalario\b|\bascenso\b|\bdespid\w+|\bacoso\b)", re.I)
INCIDENT = re.compile(r"\b(incident|outage|sev ?[0-3]|is down|went down|production (?:issue|bug)|breach)\b", re.I)
BRAINSTORM = re.compile(r"\b(brainstorm\w*|ideas? for|come up with ideas)\b", re.I)
RETRO = re.compile(r"\b(retro|retrospective|post-?mortem|lessons learned)\b", re.I)
STATUS = re.compile(r"\b(status (?:update|meeting)|stand-?up|weekly (?:sync|update)|progress update|check-?in)\b", re.I)
ALIGN = re.compile(r"\b(align(?:ment)? on|get aligned|make sure we are aligned|same page)\b", re.I)
LEARN = re.compile(r"\b(training (?:session|course|workshop)|workshop|webinar|tutorial|boot ?camp|onboarding (?:session|training)|"
                   r"learning session|teach (?:the|my|our|everyone)|walk (?:the team|everyone) through|capacitaci[oó]n|taller)\b", re.I)
_UNITS = {"k": 1_000, "thousand": 1_000, "m": 1_000_000, "million": 1_000_000}
_NUM = r"\d[\d,]*(?:\.\d+)?"
MONEY = re.compile(rf"(?:(?P<cur>[$€£])\s?(?P<n1>{_NUM})\s*(?P<u1>k|m|thousand|million)?\b|"
                   rf"(?P<n2>{_NUM})\s*(?P<u2>k|m|thousand|million)?\s*(?:usd|eur|gbp|dollars|euros|pounds)\b)", re.I)
PER_MONTH = re.compile(r"(?:per|a|/|each)\s?(?:month|mo)\b|\bmonthly\b", re.I)
TERM = re.compile(r"(\d+(?:\.\d+)?)\s*[- ]?\s*(year|yr|month|mo)s?\b", re.I)
def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().casefold()
def _number(raw: str, unit: str | None) -> float:
    return float(raw.replace(",", "")) * _UNITS.get((unit or "").lower(), 1)
def amounts(text: str, *, yearly: bool = False) -> list[float]:
    """Money amounts in `text`. With `yearly`, an amount said per month is multiplied by 12."""
    out = []
    for m in MONEY.finditer(text or ""):
        v = _number(m.group("n1") or m.group("n2"), m.group("u1") or m.group("u2"))
        if yearly and PER_MONTH.search(text[m.end():m.end() + 16]):
            v *= 12
        out.append(v)
    return out
def terms(text: str) -> list[int]:
    """Lengths in months."""
    out = []
    for m in TERM.finditer(text or ""):
        n = float(m.group(1))
        out.append(int(round(n * (12 if m.group(2).lower() in ("year", "yr") else 1))))
    return out
def is_relational(text: str) -> bool:
    return RELATIONAL.search(text or "") is not None
def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.?!])\s+|\n+", text or "") if s.strip()]
# ----------------------------------------------------------------------------------------------- the offline draft
_LEAD = re.compile(r"^(?:(?:we|i) (?:need|have|want) to (?:decide|choose|pick)(?: between| whether to| on)?|should we|shall we|"
                   r"do we|can we|whether (?:or not )?(?:to|we should)|decide (?:whether|if) (?:to|we should)|"
                   r"decide (?:between|on)|choose between|pick between|between)\s+", re.I)
def _clean_clause(c: str) -> str:
    c = re.sub(r"^(?:and|or|either|then)\s+", "", c.strip(" ,;:?.!\"'"), flags=re.I)
    return c[:120].strip()
def extract_options(intent: str) -> tuple[str, list[dict[str, Any]], bool]:
    """(decision title, options, yes_no). Finds the sentence that offers a choice."""
    for sent in _sentences(intent):
        if re.match(r"^[-*\d]", sent) and " or " not in sent.lower():
            continue
        if " or " not in sent.lower():
            continue
        lead = _LEAD.match(sent)
        body = sent[lead.end():] if lead else sent
        pattern = r"\s+or\s+|\s*,(?!\d)\s*(?:or\s+)?|\s+and\s+" if lead and "between" in lead.group(0).lower() else r"\s+or\s+|\s*,(?!\d)\s*(?:or\s+)?"
        clauses, seen = [], set()
        for c in re.split(pattern, body):
            c = _clean_clause(c)
            if len(c) >= 2 and c.casefold() not in seen:
                clauses.append(c)
                seen.add(c.casefold())
        if len(clauses) < 2:
            continue
        options = []
        for c in clauses[:6]:
            o: dict[str, Any] = {"label": c[:120], "detail": ""}
            a, t = amounts(c, yearly=True), terms(c)
            if a:
                o["amount"] = a[0]
            if t:
                o["term_months"] = t[0]
            options.append(o)
        return sent[:200].rstrip(), options, False
    for sent in _sentences(intent):
        if re.match(r"(?i)^(?:should we|shall we|do we|can we|whether|decide (?:whether|if)|approve|(?:we|i) need to decide (?:whether|if))\b", sent):
            body = _clean_clause(_LEAD.sub("", sent))
            return sent[:200].rstrip(), [{"label": "Go ahead", "detail": body}, {"label": "Do not go ahead", "detail": body}], True
    return "", [], False
def _detect_format(text: str) -> str:
    for name, rx in (("incident", INCIDENT), ("retro", RETRO), ("brainstorm", BRAINSTORM), ("status", STATUS), ("alignment", ALIGN), ("learning", LEARN)):
        if rx.search(text):
            return name
    return "decision"
def _duration(text: str, default: int = 30) -> int:
    m = re.search(r"(\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|min)\b", text, re.I)
    if not m:
        return default
    n = float(m.group(1)) * (60 if m.group(2).lower().startswith("h") else 1)
    return int(min(max(n, 5), 480))
def _member_view(m: dict[str, Any]) -> tuple[str, str]:
    name = (m.get("name") or "").strip()
    return name, (name.split()[0] if name else "")
def match_members(text: str, members: list[dict[str, Any]], owner_id: str) -> list[dict[str, Any]]:
    """Members the text names: by e-mail, by full name, or by a capitalised first name that no other member shares."""
    firsts = Counter(_member_view(m)[1].casefold() for m in members)
    low = (text or "").casefold()
    found = []
    for m in members:
        if m["user_id"] == owner_id:
            continue
        name, first = _member_view(m)
        email = (m.get("email") or "").casefold()
        hit = bool(email and email in low)
        if not hit and name:
            hit = re.search(rf"\b{re.escape(name)}\b", text, re.I) is not None
        if not hit and len(first) >= 2 and firsts[first.casefold()] == 1:
            hit = re.search(rf"\b{re.escape(first)}\b", text) is not None  # capitalised only, so "will" is not Will
        if hit:
            found.append(m)
    return found
_NAMED = re.compile(r"(?i:\binvite|\binclude|\bincluding|\bloop in|\bask|\bcc|\b(?:meeting|meet|call|sync|chat|1[:\-]1|review) with|\btalk to)\s+"
                    r"((?:[A-Z][\w'-]+)(?:(?:\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*)[A-Z][\w'-]+)*)")
def unmatched_names(text: str, members: list[dict[str, Any]]) -> list[str]:
    known = set()
    for m in members:
        name, first = _member_view(m)
        known |= {name.casefold(), first.casefold()}
    out: list[str] = []
    for mt in _NAMED.finditer(text or ""):
        for n in re.split(r"\s*,\s*(?:and\s+)?|\s+and\s+|\s*&\s*", mt.group(1)):
            n = n.strip()
            if n and n.casefold() not in known and n not in out and n.casefold() not in {"i", "the", "we", "me", "you"}:
                out.append(n)
    for e in re.findall(r"[\w.+-]+@[\w-]+\.[\w.-]+", text or ""):
        if e.casefold() not in {(m.get("email") or "").casefold() for m in members} and e not in out:
            out.append(e)
    return out[:20]
def suggest_constraints(text: str) -> list[dict[str, Any]]:
    """Limits the owner stated, as suggestions. Each carries the exact words it came from."""
    out: list[dict[str, Any]] = []
    cap = r"(?:no more than|not more than|at most|up to|under|below|max(?:imum)?(?: of)?|capped? at|cannot exceed|can'?t exceed|must not exceed|not exceed|nothing above|nothing over)"
    for m in re.finditer(rf"\b{cap}\s*(?P<money>{MONEY.pattern})", text, re.I):
        a = amounts(m.group("money"), yearly=True)
        if a:
            out.append({"kind": "max_amount", "params": {"max": a[0]}, "quote": m.group(0).strip()})
    for m in re.finditer(rf"\b(?:{cap}|not longer than|no longer than|shorter than)\s*(?P<t>\d+(?:\.\d+)?\s*[- ]?\s*(?:year|yr|month|mo)s?)\b", text, re.I):
        t = terms(m.group("t"))
        if t:
            out.append({"kind": "max_term_months", "params": {"max": t[0]}, "quote": m.group(0).strip()})
    for m in re.finditer(rf"\bapprov\w*\s+(?:for\s+)?(?:anything\s+|everything\s+)?(?:above|over)\s*(?P<money>{MONEY.pattern})", text, re.I):
        a = amounts(m.group("money"), yearly=True)
        if a:
            out.append({"kind": "approval_above", "params": {"amount": a[0]}, "quote": m.group(0).strip()})
    roles = r"legal|finance|security|compliance|hr|procurement"
    for m in re.finditer(rf"\b(?P<r>{roles})\s+(?:must\s+|needs?\s+to\s+|has\s+to\s+|should\s+)?(?:sign[- ]?off|approv\w+)|\bsign[- ]?off\s+(?:from|by)\s+(?P<r2>{roles})\b", text, re.I):
        out.append({"kind": "required_signoff", "params": {"role": (m.group("r") or m.group("r2")).lower()}, "quote": m.group(0).strip()})
    for sent in _sentences(text):
        if re.match(r"(?i)^(?:never|must not|do not|don'?t|no auto[- ]?renew)\b", sent) and len(out) < 12:
            out.append({"kind": "rule", "params": {"text": sent[:500]}, "quote": sent[:500]})
    return out
def _short_title(text: str, limit: int = 80) -> str:
    text = text.strip().rstrip(" ?.!")
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(" ,;:") + "..."
def offline_draft(intent: str, members: list[dict[str, Any]], owner_id: str, default_minutes: int = 30) -> ExtensyvDraft:
    intent = (intent or "").strip()
    first = _sentences(intent)[0] if intent else ""
    title, options, yes_no = extract_options(intent)
    fmt = _detect_format(intent)
    d = ExtensyvDraft(title=_short_title(title or first or "New Extensyv"), objective=first[:2000], format=fmt,
                    duration_minutes=_duration(intent, default_minutes))
    bullets = [re.sub(r"^[-*\d.)\s]+", "", ln).strip() for ln in intent.splitlines() if re.match(r"^\s*(?:[-*]|\d+[.)])\s+", ln)]
    d.agenda = bullets[:20]
    if options and fmt == "decision":
        d.decisions = [DraftDecision(title=title.rstrip(" ?.!")[:200] or d.title, decision_type="approval" if yes_no else "other",
                                     options=[DraftOption(**o) for o in options])]
    if not d.agenda:
        d.agenda = [x.title for x in d.decisions] or [d.title]
    if fmt == "alignment":
        d.format_config = {"briefing": intent[:20000]}
    elif fmt == "learning":
        d.format_config = {"material": intent[:20000]}  # one lesson; the owner splits it into modules and adds the quiz later
    d.suggested_constraints = [SuggestedConstraint(**c, reason="You wrote: \"" + c["quote"][:200] + "\"") for c in suggest_constraints(intent)]
    d.invitees = [DraftInvitee(user_id=m["user_id"]) for m in match_members(intent, members, owner_id)]
    d.unmatched = unmatched_names(intent, members)
    return d
# ----------------------------------------------------------------------------------------------- checking a draft
def _quote_supports(c: SuggestedConstraint, source: str) -> str | None:
    """None when the suggestion is grounded in the owner's words, otherwise the reason it is not."""
    quote = _norm(c.quote)
    if len(quote) < 3 or quote not in _norm(source):
        return "it does not quote the owner's words"
    p = c.params
    if c.kind in ("max_amount", "approval_above"):
        value = p.get("max" if c.kind == "max_amount" else "amount")
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return "its amount is not a number"
        if not any(abs(a - float(value)) <= max(1.0, 0.005 * a) for a in amounts(c.quote, yearly=True)):
            return "its amount is not in the owner's words"
    elif c.kind == "max_term_months":
        value = p.get("max")
        if not isinstance(value, (int, float)) or isinstance(value, bool) or int(round(value)) not in terms(c.quote):
            return "its term is not in the owner's words"
    elif c.kind == "required_signoff":
        if _norm(str(p.get("role", ""))) not in _norm(c.quote):
            return "its role is not in the owner's words"
    elif c.kind == "rule":
        if _norm(str(p.get("text", ""))) not in _norm(source):
            return "its text is not the owner's words"
    return None
def _keep_constraints(items: list[SuggestedConstraint], source: str, notes: list[str]) -> list[dict[str, Any]]:
    out = []
    for c in items:
        why = None if c.kind in SUGGESTABLE else "that kind of limit is not suggested from words"
        why = why or _quote_supports(c, source)
        if why is None:
            try:
                parsed = cons.parse([{"kind": c.kind, "params": dict(c.params), "label": c.label}])[0]
            except (ValueError, TypeError) as e:
                why = f"it is not valid ({str(e)[:80]})"
        if why:
            notes.append(f"A suggested limit ({c.kind}) was left out because {why}.")
            continue
        out.append({"kind": parsed.kind, "params": parsed.params, "label": parsed.label, "quote": c.quote.strip(),
                    "reason": c.reason or f"You wrote: \"{c.quote.strip()[:200]}\"", "suggested": True})
    return out
def check(d: ExtensyvDraft, *, source: str, members: list[dict[str, Any]], owner_id: str, signals: str = "") -> dict[str, Any]:
    """The draft the owner sees. `source` is what the owner wrote, `signals` adds other words that bear on the type of meeting
    (such as a calendar title)."""
    notes = list(d.notes)
    by_id = {m["user_id"]: m for m in members}
    invitees, unmatched, seen = [], list(d.unmatched), {owner_id}
    for inv in d.invitees:
        m = by_id.get(inv.user_id)
        if m is None:
            notes.append("A person the assistant named is not a member of this organization, so they were not invited.")
            continue
        if inv.user_id in seen:
            continue
        seen.add(inv.user_id)
        level = inv.authority_level if inv.authority_level in LEVELS else "consulted"
        invitees.append({"user_id": m["user_id"], "name": m.get("name", ""), "email": m.get("email", ""), "authority_level": level})
    decisions = []
    for x in d.decisions:
        opts = [o.model_dump(exclude_none=True) for o in x.options]
        if not opts:
            notes.append(f"The decision \"{x.title}\" had no options, so it was left out.")
            continue
        decisions.append({"title": x.title, "description": x.description,
                          "decision_type": x.decision_type if x.decision_type in DECISION_TYPES else "other", "options": opts})
    fmt = d.format if d.format in formats.FORMATS else "decision"
    if fmt != d.format:
        notes.append(f"The format \"{d.format}\" does not exist, so this is a decision.")
    live, live_reason = d.live_recommended, d.live_reason
    if is_relational(source + "\n" + signals):
        fmt, live = "conversation_prep", True
        live_reason = live_reason or ("This is a conversation about a person. It needs the people in the room, so Extensyv prepares each "
                                      "person privately and suggests a short live conversation instead of letting agents deliberate.")
        if decisions:
            notes.append("Decisions were removed: a conversation about a person is not decided by agents.")
        decisions = []
        if d.format != "conversation_prep":
            notes.append("The type was changed to conversation prep.")
    config = dict(d.format_config)
    try:
        config = formats.validate_config(fmt, config, objective=d.objective, has_decisions=bool(decisions))
    except Invalid as e:
        if fmt == "conversation_prep" and decisions:  # unreachable (cleared above) but keep the rule explicit
            decisions = []
        notes.append(f"The {fmt} format could not be set up from your words ({e.message}), so this is a plain decision.")
        fmt, config = "decision", {}
        config = formats.validate_config("decision", {}, objective=d.objective, has_decisions=bool(decisions))
    return {"title": d.title.strip() or "New Extensyv", "objective": d.objective, "agenda": [a.strip() for a in d.agenda if a.strip()],
            "format": fmt, "format_config": config, "duration_minutes": d.duration_minutes, "start_time": None,
            "decisions": decisions, "invitees": invitees, "unmatched": unmatched[:60],
            "suggested_constraints": _keep_constraints(d.suggested_constraints, source, notes),
            "live_recommended": live, "live_reason": live_reason if live else "", "notes": notes[:12], "source": {}}
# ----------------------------------------------------------------------------------------------- the whole thing
def members_of(s: Session, org_id: str) -> list[dict[str, Any]]:
    rows = s.exec(select(User, Membership).where(Membership.org_id == org_id, Membership.user_id == User.id,
                                                 Membership.status == "active", User.status == "active",
                                                 Membership.role.notin_(["guest", "auditor"]))).all()  # people who can deliberate
    return sorted(({"user_id": u.id, "name": u.name, "email": (u.email or "").lower(), "title": u.title} for u, _ in rows),
                  key=lambda m: (m["name"].casefold(), m["user_id"]))
def merge_calendar(draft: dict[str, Any], cal: dict[str, Any]) -> dict[str, Any]:
    """Facts from the calendar event (time, length, attendees) win; the owner's words decide the decisions and limits."""
    out = dict(draft)
    out["title"] = draft["title"] if draft["title"] != "New Extensyv" else cal.get("title", draft["title"])
    out["start_time"] = cal.get("start_time")
    out["duration_minutes"] = cal.get("duration_minutes") or draft["duration_minutes"]
    out["source"] = {**draft.get("source", {}), "calendar": cal.get("source", {})}
    have = {i["user_id"] for i in draft["invitees"]}
    out["invitees"] = draft["invitees"] + [i for i in cal.get("invitees", []) if i["user_id"] not in have]
    out["unmatched"] = sorted(set(draft["unmatched"]) | set(cal.get("unmatched_attendees", [])))[:60]
    if not draft["decisions"] and cal.get("agenda"):
        out["agenda"] = cal["agenda"]
    return out
async def draft(llm: Any, s: Session, org_id: str, owner_id: str, intent: str, *, thread: str = "",
                calendar: dict[str, Any] | None = None) -> dict[str, Any]:
    """The draft for the owner to review. Creates nothing."""
    intent = (intent or "").strip()[:MAX_INTENT]
    thread = (thread or "").strip()[:MAX_THREAD]
    if not intent and not calendar:
        raise Invalid("Describe the meeting in a few words")
    members = members_of(s, org_id)
    from ..services import app_settings
    offline = offline_draft(intent, members, owner_id, int(app_settings.for_org(org_id, "setup_default_duration_minutes")))
    source, source_note, chosen = "offline", "", offline
    if intent and getattr(llm, "provider", "mock") != "mock":
        user = json.dumps({"intent": intent, "thread": thread, "calendar": {k: calendar.get(k) for k in ("title", "agenda", "start_time")} if calendar else None,
                           "members": [{"user_id": m["user_id"], "name": m["name"], "title": m["title"]} for m in members],
                           "owner_id": owner_id}, default=str, indent=2)
        try:
            chosen = await llm.structured(station="extensyv_setup", system=load_prompt("extensyv_setup"), user=user, schema=ExtensyvDraft,
                                          offline=lambda: offline)
            source = "assistant"
        except Exception as e:  # noqa: BLE001 - the owner is told, and gets the plain reading of their words
            chosen, source_note = offline, f"The assistant could not read this ({type(e).__name__}), so this draft is a plain reading of your words."
    out = check(chosen, source=intent + ("\n" + thread if thread else ""), members=members, owner_id=owner_id,
                signals=(calendar or {}).get("title", ""))
    if source_note:
        out["notes"].insert(0, source_note)
    if calendar:
        out = merge_calendar(out, calendar)
    out["source"] = {**out.get("source", {}), "drafted_by": source}
    return out
def start_time_of(d: dict[str, Any]) -> datetime | None:
    raw = d.get("start_time")
    return datetime.fromisoformat(raw) if isinstance(raw, str) and raw else None
