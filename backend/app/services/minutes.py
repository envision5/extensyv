"""Formal minutes of an Extensyv and written resolutions of single decisions, as HTML or PDF (fpdf2).

Everything comes from the database and the hash-chained ledger: attendees and their authority, notice given,
quorum, each motion with its rule, the vote by name, the result and resolution text, sign-offs, dissent notes
(only while their author has not been erased) and the ledger head hash with its verification result.
"""
from __future__ import annotations

import html
from typing import Any

from sqlmodel import Session, select

from .. import crypto
from ..models import Decision, Mandate, Extensyv, Organization, Signoff, User
from ..util import iso, to_utc
from . import governance, ledger
from .errors import Invalid

FORMATS = {"html", "pdf"}
RULE_TEXT = {
    "single": "single decider",
    "majority": "simple majority of votes cast",
    "supermajority": "supermajority",
    "unanimous": "unanimous consent of all voters",
    "approvers": "approval by every named approver",
    "consent": "consent (passes unless someone objects)",
}


# ----------------------------------------------------------------------------------------------- the record
def _names(s: Session, ids: set[str]) -> dict[str, str]:
    return {u.id: u.name for u in s.exec(select(User).where(User.id.in_(ids))).all()} if ids else {}


def _rule_text(d: Decision) -> str:
    t = RULE_TEXT.get(d.rule or "single", d.rule)
    if d.rule == "supermajority":
        t += f" of {(d.threshold or governance.DEFAULT_SUPERMAJORITY):.0%} of votes cast"
    extras = []
    if d.quorum is not None:
        extras.append(f"quorum {d.quorum:.0%} of eligible voters" if d.quorum <= 1 else f"quorum {int(d.quorum)} voters")
    if d.veto_ids:
        extras.append("veto: " + ", ".join(d.veto_ids))
    if d.approver_ids:
        extras.append("approvers: " + ", ".join(d.approver_ids))
    return t + (f" ({'; '.join(extras)})" if extras else "")


def decision_record(s: Session, d: Decision, names: dict[str, str]) -> dict[str, Any]:
    nm = lambda u: names.get(u, u)  # noqa: E731
    label = {o["id"]: o["label"] for o in d.options}
    chosen = next((o for o in d.options if o["id"] == d.chosen_option_id), None)
    t = governance.tally(s, d)
    votes = governance.list_votes(s, d) if t is not None else []
    for v in votes:
        v["name"] = nm(v["user_id"])
    dissent = [{"name": v["name"], "choice": v["choice"], "note": v["note"]} for v in votes
               if v["choice"] in ("reject", "abstain") and isinstance(v["note"], str) and v["note"]
               and v["note"] != crypto.ERASED]
    signoffs = [{"role": x.role, "name": nm(x.user_id), "note": x.note, "at": iso(x.created_at)}
                for x in s.exec(select(Signoff).where(Signoff.decision_id == d.id).order_by(Signoff.created_at)).all()]
    if d.status == "decided" and chosen:
        how = (f"Carried by {d.rule} vote: {d.outcome_reason}." if t is not None
               else f"Decided by {nm(d.decider_id)}, the named decider.")
        detail = f" ({chosen['detail']})" if chosen.get("detail") else ""
        resolution = f"RESOLVED, that \"{chosen['label']}\"{detail} is adopted. {how}"
        result = "carried" if t is not None else "decided"
    elif d.status == "failed":
        resolution = f"The motion was not carried: {d.outcome_reason or 'no decision was reached'}."
        result = "not carried"
    else:
        resolution, result = "Pending: no resolution has been adopted.", "pending"
    return {
        "id": d.id, "title": d.title, "description": d.description, "rule": d.rule or "single",
        "rule_text": _rule_text(d), "decider": nm(d.decider_id), "status": d.status, "result": result,
        "options": [{"id": o["id"], "label": o["label"]} for o in d.options],
        "notice_hours": d.notice_hours or 0, "deadline": iso(d.deadline), "voting_deadline": iso(d.voting_deadline),
        "tally": t, "quorum_met": (t or {}).get("quorum_met", True),
        "votes": [{"name": v["name"], "choice": v["choice"],
                   "option": label.get(v["option_id"]) if v["option_id"] else None} for v in votes],
        "chosen": chosen["label"] if chosen else None, "resolution": resolution, "signoffs": signoffs,
        "dissent": dissent,
    }


def extensyv_record(s: Session, m: Extensyv) -> dict[str, Any]:
    from .orgs import functional_roles
    org = s.get(Organization, m.org_id)
    mandates = s.exec(select(Mandate).where(Mandate.extensyv_id == m.id).order_by(Mandate.created_at)).all()
    decisions = s.exec(select(Decision).where(Decision.extensyv_id == m.id).order_by(Decision.created_at)).all()
    users = {u.id: u for u in s.exec(select(User).where(User.id.in_([x.user_id for x in mandates]))).all()}
    names = {uid: u.name for uid, u in users.items()}
    names.update(_names(s, {d.decider_id for d in decisions} - set(names)))
    attendees = [{"name": names.get(x.user_id, x.user_id), "title": getattr(users.get(x.user_id), "title", ""),
                  "authority": ("owner, " if x.user_id == m.owner_id else "") + x.authority_level,
                  "roles": functional_roles(s, m.org_id, x.user_id), "mandate_locked": x.locked}
                 for x in mandates]
    notice = (to_utc(m.start_time) - to_utc(m.created_at)).total_seconds() / 3600
    v = ledger.verify(s, m.id)
    return {
        "title": m.title, "objective": m.objective, "organization": org.name if org else m.org_id,
        "status": m.status, "convened_by": names.get(m.owner_id, m.owner_id), "start_time": iso(m.start_time),
        "called_at": iso(m.created_at), "notice_hours": round(max(notice, 0), 1), "attendees": attendees,
        "decisions": [decision_record(s, d, names) for d in decisions],
        "ledger": {"head": v["head"], "events": v["events"], "verified": v["ok"], "broken_at": v["broken_at"]},
    }


# ----------------------------------------------------------------------------------------------- HTML
def _e(x: Any) -> str:
    return html.escape("" if x is None else str(x))


def _decision_html(d: dict[str, Any], level: str = "h2") -> str:
    out = [f"<{level}>{_e(d['title'])}</{level}>"]
    if d["description"]:
        out.append(f"<p>{_e(d['description'])}</p>")
    out.append(f"<p><b>Rule:</b> {_e(d['rule_text'])}. <b>Decider/chair:</b> {_e(d['decider'])}.")
    if d["notice_hours"]:
        out.append(f" <b>Notice:</b> {d['notice_hours']:g} hours.")
    out.append("</p>")
    out.append("<p><b>Options:</b> " + "; ".join(_e(o["label"]) for o in d["options"]) + "</p>")
    t = d["tally"]
    if t is not None:
        need = t.get("quorum_required") or 0
        out.append(f"<p><b>Quorum:</b> {'reached' if t['quorum_met'] else 'NOT reached'} ({t['cast']} of "
                   f"{t['eligible']} eligible voted{f', {need} required' if need else ''}).</p>")
        out.append("<table><tr><th>Voter</th><th>Vote</th><th>Option</th></tr>" + "".join(
            f"<tr><td>{_e(v['name'])}</td><td>{_e(v['choice'])}</td><td>{_e(v['option'] or '')}</td></tr>"
            for v in d["votes"]) + "</table>")
        counts = ", ".join(f"{_e(o['label'])}: {t['approve_by_option'].get(o['id'], 0)}" for o in d["options"])
        out.append(f"<p><b>Tally:</b> {counts}; against: {t['reject']}; abstain: {t['abstain']}.</p>")
    out.append(f"<p><b>Result:</b> {_e(d['result'])}.</p>")
    out.append(f"<p class='resolution'>{_e(d['resolution'])}</p>")
    if d["signoffs"]:
        out.append("<p><b>Sign-offs:</b> " + "; ".join(
            f"{_e(x['name'])} ({_e(x['role'])}, {_e(x['at'])})" for x in d["signoffs"]) + "</p>")
    if d["dissent"]:
        out.append("<p><b>Dissent recorded:</b></p><ul>" + "".join(
            f"<li>{_e(x['name'])} ({_e(x['choice'])}): {_e(x['note'])}</li>" for x in d["dissent"]) + "</ul>")
    return "".join(out)


_CSS = ("body{font-family:Georgia,serif;max-width:52rem;margin:2rem auto;color:#111}h1{margin-bottom:.2rem}"
        "table{border-collapse:collapse}td,th{border:1px solid #999;padding:.2rem .5rem;text-align:left}"
        ".resolution{font-style:italic}.meta{color:#444}code{font-size:.85em;word-break:break-all}")


def _ledger_html(lg: dict[str, Any]) -> str:
    return (f"<h2>Record integrity</h2><p>Ledger events: {lg['events']}. Head hash: <code>{_e(lg['head'])}</code>. "
            f"Verification: {'chain intact' if lg['verified'] else 'BROKEN at ' + _e(lg['broken_at'])}.</p>")


def minutes_html(rec: dict[str, Any]) -> str:
    att = "".join(f"<li>{_e(a['name'])}{', ' + _e(a['title']) if a['title'] else ''} — {_e(a['authority'])}"
                  f"{' (' + _e(', '.join(a['roles'])) + ')' if a['roles'] else ''}</li>" for a in rec["attendees"])
    body = "".join(_decision_html(d) for d in rec["decisions"]) or "<p>No motions.</p>"
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>Minutes: {_e(rec['title'])}</title>"
            f"<style>{_CSS}</style></head><body><h1>Minutes: {_e(rec['title'])}</h1>"
            f"<p class='meta'>{_e(rec['organization'])}. Convened by {_e(rec['convened_by'])} for "
            f"{_e(rec['start_time'])}. Status: {_e(rec['status'])}.</p>"
            f"<p><b>Objective:</b> {_e(rec['objective'])}</p>"
            f"<p><b>Notice given:</b> called {_e(rec['called_at'])}, {rec['notice_hours']:g} hours before the "
            f"start.</p><h2>Attendees and authority</h2><ul>{att}</ul><h2>Motions and decisions</h2>{body}"
            f"{_ledger_html(rec['ledger'])}</body></html>")


def resolution_html(rec: dict[str, Any], d: dict[str, Any]) -> str:
    return (f"<!doctype html><html><head><meta charset='utf-8'><title>Resolution: {_e(d['title'])}</title>"
            f"<style>{_CSS}</style></head><body><h1>Written resolution</h1>"
            f"<p class='meta'>{_e(rec['organization'])} — {_e(rec['title'])}</p>{_decision_html(d)}"
            f"{_ledger_html(rec['ledger'])}</body></html>")


# ----------------------------------------------------------------------------------------------- PDF
_LATIN = str.maketrans({"—": "-", "–": "-", "‘": "'", "’": "'", "“": '"', "”": '"', "…": "...", "•": "*",
                        "€": "EUR", "\u00a0": " "})


def _t(x: Any) -> str:
    """Core PDF fonts are Latin-1 only."""
    return ("" if x is None else str(x)).translate(_LATIN).encode("latin-1", "replace").decode("latin-1")


class _Pdf:
    def __init__(self, title: str):
        from fpdf import FPDF
        self.pdf = FPDF(format="A4")
        self.pdf.set_title(_t(title))
        self.pdf.set_auto_page_break(True, margin=15)
        self.pdf.add_page()
        self.pdf.set_margins(18, 18, 18)

    def text(self, s: str, size: int = 10, style: str = "", gap: float = 1.5) -> None:
        self.pdf.set_font("Helvetica", style, size)
        self.pdf.multi_cell(0, size * 0.5, _t(s), new_x="LMARGIN", new_y="NEXT")
        self.pdf.ln(gap)

    def decision(self, d: dict[str, Any]) -> None:
        self.text(d["title"], 12, "B")
        if d["description"]:
            self.text(d["description"])
        self.text(f"Rule: {d['rule_text']}. Decider/chair: {d['decider']}."
                  + (f" Notice: {d['notice_hours']:g} hours." if d["notice_hours"] else ""))
        self.text("Options: " + "; ".join(o["label"] for o in d["options"]))
        t = d["tally"]
        if t is not None:
            self.text(f"Quorum: {'reached' if t['quorum_met'] else 'NOT reached'} ({t['cast']} of {t['eligible']} "
                      f"eligible voted).")
            for v in d["votes"]:
                self.text(f"  {v['name']}: {v['choice']}" + (f" - {v['option']}" if v["option"] else ""), gap=0.5)
            counts = ", ".join(f"{o['label']}: {t['approve_by_option'].get(o['id'], 0)}" for o in d["options"])
            self.text(f"Tally: {counts}; against: {t['reject']}; abstain: {t['abstain']}.")
        self.text(f"Result: {d['result']}.", style="B")
        self.text(d["resolution"], style="I")
        for x in d["signoffs"]:
            self.text(f"Signed off: {x['name']} as {x['role']} ({x['at']})", gap=0.5)
        for x in d["dissent"]:
            self.text(f"Dissent - {x['name']} ({x['choice']}): {x['note']}", gap=0.5)
        self.pdf.ln(3)

    def ledger(self, lg: dict[str, Any]) -> None:
        self.text("Record integrity", 12, "B")
        self.text(f"Ledger events: {lg['events']}. Head hash: {lg['head']}. Verification: "
                  f"{'chain intact' if lg['verified'] else 'BROKEN at ' + str(lg['broken_at'])}.", 9)

    def bytes(self) -> bytes:
        return bytes(self.pdf.output())


def minutes_pdf(rec: dict[str, Any]) -> bytes:
    p = _Pdf(f"Minutes: {rec['title']}")
    p.text(f"Minutes: {rec['title']}", 16, "B")
    p.text(f"{rec['organization']}. Convened by {rec['convened_by']} for {rec['start_time']}. Status: {rec['status']}.")
    if rec["objective"]:
        p.text(f"Objective: {rec['objective']}")
    p.text(f"Notice given: called {rec['called_at']}, {rec['notice_hours']:g} hours before the start.")
    p.text("Attendees and authority", 12, "B")
    for a in rec["attendees"]:
        p.text(f"  {a['name']}{', ' + a['title'] if a['title'] else ''} - {a['authority']}"
               + (f" ({', '.join(a['roles'])})" if a["roles"] else ""), gap=0.5)
    p.text("Motions and decisions", 12, "B")
    for d in rec["decisions"]:
        p.decision(d)
    p.ledger(rec["ledger"])
    return p.bytes()


def resolution_pdf(rec: dict[str, Any], d: dict[str, Any]) -> bytes:
    p = _Pdf(f"Resolution: {d['title']}")
    p.text("Written resolution", 16, "B")
    p.text(f"{rec['organization']} - {rec['title']}")
    p.decision(d)
    p.ledger(rec["ledger"])
    return p.bytes()


# ----------------------------------------------------------------------------------------------- entry points
def render_minutes(s: Session, m: Extensyv, fmt: str) -> tuple[bytes, str]:
    if fmt not in FORMATS:
        raise Invalid("format must be pdf or html")
    rec = extensyv_record(s, m)
    if fmt == "html":
        return minutes_html(rec).encode(), "text/html; charset=utf-8"
    return minutes_pdf(rec), "application/pdf"


def render_resolution(s: Session, d: Decision, fmt: str) -> tuple[bytes, str]:
    if fmt not in FORMATS:
        raise Invalid("format must be pdf or html")
    m = s.get(Extensyv, d.extensyv_id)
    rec = extensyv_record(s, m)
    dr = next(x for x in rec["decisions"] if x["id"] == d.id)
    if fmt == "html":
        return resolution_html(rec, dr).encode(), "text/html; charset=utf-8"
    return resolution_pdf(rec, dr), "application/pdf"
