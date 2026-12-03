"""Alignment / kickoff: agents read the owner's briefing against their person's mandate and raise questions and
concerns; the owner answers (POST /answers); every participant acknowledges understanding or flags disagreement
(POST /acknowledge). The outcome (Q&A, acknowledgments, open concerns) is recompiled after each human input."""
from __future__ import annotations

from typing import Any

from sqlmodel import select

from ...agents.format_schemas import FormatTask
from ...db import session_scope
from ...models import FormatEntry, Mandate, Extensyv, User
from ...util import iso
from . import outcomes
from .engine import Engine, add_entry, advocates


async def run(eng: Engine) -> None:
    mid = eng.extensyv_id
    ctx = eng.ctx()
    st = eng.station("briefing")
    users = advocates(ctx)
    outs = await eng.each(ctx, users, lambda u: st.run(FormatTask(user_id=u, round=0), ctx))
    n = 0
    for u in users:
        out = outs.get(u)
        if out is None:
            continue
        add_entry(mid, u, "review", out.understanding, out.model_dump(), round=0)
        for kind, texts in (("question", out.questions), ("concern", out.concerns)):
            for text in texts:
                n += 1
                add_entry(mid, u, "question", text, {"question_id": f"q-{n}", "type": kind}, round=0)
        await eng.pause()
    compile_outcome(mid, announce=True)


def compile_outcome(extensyv_id: str, announce: bool = False, actor_id: str = "system") -> Any:  # noqa: ANN401
    with session_scope() as s:
        extensyv = s.get(Extensyv, extensyv_id)
        rows = s.exec(select(FormatEntry).where(FormatEntry.extensyv_id == extensyv_id,
                                                FormatEntry.kind.in_(["review", "question", "answer", "ack"]))
                      .order_by(FormatEntry.created_at)).all()
        participants = list(s.exec(select(Mandate.user_id).where(Mandate.extensyv_id == extensyv_id)
                                   .order_by(Mandate.created_at)).all())
        names = {u.id: u.name for u in s.exec(select(User).where(User.id.in_(participants))).all()}
        briefing = (extensyv.format_config or {}).get("briefing", "")
    answers: dict[str, FormatEntry] = {}
    acks: dict[str, FormatEntry] = {}
    for e in rows:
        if e.kind == "answer":
            answers[e.payload.get("question_id")] = e  # the latest answer wins
        elif e.kind == "ack":
            acks[e.user_id] = e
    qa = []
    for e in rows:
        if e.kind != "question":
            continue
        a = answers.get(e.payload["question_id"])
        qa.append({"question_id": e.payload["question_id"], "type": e.payload.get("type", "question"),
                   "raised_by": e.user_id, "raised_by_name": names.get(e.user_id, e.user_id), "text": e.content,
                   "answer": a.content if a else None, "answered_at": iso(a.created_at) if a else None})
    acknowledgments = [{"user_id": uid, "name": names.get(uid, uid), "status": e.payload.get("status"),
                        "note": e.payload.get("note", ""), "at": iso(e.created_at)} for uid, e in acks.items()]
    open_concerns = [{"source": q["type"], "question_id": q["question_id"], "user_id": q["raised_by"],
                      "text": q["text"]} for q in qa if q["answer"] is None and q["type"] == "concern"]
    open_concerns += [{"source": "disagreement", "user_id": a["user_id"], "text": a["note"] or "Disagrees"}
                      for a in acknowledgments if a["status"] == "disagree"]
    payload = {
        "briefing": briefing,
        "understanding": [{"user_id": e.user_id, "name": names.get(e.user_id, e.user_id), "text": e.content}
                          for e in rows if e.kind == "review"],
        "qa": qa, "open_questions": sum(1 for q in qa if q["answer"] is None),
        "acknowledgments": acknowledgments,
        "pending_acknowledgments": [u for u in participants if u not in acks],
        "open_concerns": open_concerns,
        "aligned": bool(participants) and all(u in acks and acks[u].payload.get("status") == "understood"
                                              for u in participants) and not open_concerns,
    }
    return outcomes.save(extensyv_id, "alignment", payload, announce=announce, actor_id=actor_id)
