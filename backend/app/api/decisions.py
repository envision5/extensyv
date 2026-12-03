from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Response
from sqlmodel import Session, select

from ..db import get_session
from ..models import Card, Commitment, DeliberationMessage, User
from ..runtime import Runtime
from ..schemas.api import DecideIn, DecisionCreate, MessageIn, SignoffIn, VoteIn
from ..services import cards as cards_svc
from ..services import decisions as svc
from ..services import governance as gov_svc
from ..services import minutes as minutes_svc
from ..services import messages as msg_svc
from ..services import extensyvs as extensyv_svc
from ..services.errors import NotFound
from ..util import iso
from .deps import Auth, auth_context, require_participant, require_reader, runtime

router = APIRouter(prefix="/api", tags=["decisions"])


def message_out(m: DeliberationMessage, names: dict[str, str]) -> dict:
    who = m.actor_id.removeprefix("agent:")
    return {"id": m.id, "seq": m.seq, "extensyv_id": m.extensyv_id, "decision_id": m.decision_id, "actor_id": m.actor_id,
            "actor_kind": m.actor_kind, "actor_name": "Extensyv" if m.actor_kind == "system" else names.get(who, who),
            "iteration": m.iteration, "round": m.round, "kind": m.kind, "content": m.content, "metadata": m.meta,
            "created_at": iso(m.created_at)}


def _names(s: Session, ids: set[str]) -> dict[str, str]:
    return {u.id: u.name for u in s.exec(select(User).where(User.id.in_(ids))).all()} if ids else {}


def _check_access(s: Session, decision_id: str, auth: Auth):
    d = s.get(svc.Decision, decision_id)
    if not d:
        raise NotFound("Decision not found")
    try:
        require_participant(s, d.extensyv_id, auth)
    except NotFound as e:
        raise NotFound("Decision not found") from e
    return d


def _out(s: Session, d) -> dict:
    """decision_out, which includes the governance fields (rule, voters, quorum, ..., live `tally`)."""
    return extensyv_svc.decision_out(s, d)


def _reader_access(s: Session, decision_id: str, auth: Auth):
    d = s.get(svc.Decision, decision_id)
    if not d:
        raise NotFound("Decision not found")
    try:
        require_reader(s, d.extensyv_id, auth)
    except NotFound as e:
        raise NotFound("Decision not found") from e
    return d


@router.post("/decisions/{decision_id}/votes")
async def cast_vote(decision_id: str, body: VoteIn, auth: Auth = Depends(auth_context),
                    rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    """A human's vote on a voting-rule decision. Returns the live tally."""
    _check_access(s, decision_id, auth)
    return await gov_svc.cast_vote(rt, decision_id, auth.user.id, body.choice, body.option_id, body.note)


@router.get("/decisions/{decision_id}/votes")
def list_votes(decision_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    d = _reader_access(s, decision_id, auth)
    return {"rule": d.rule, "tally": gov_svc.tally(s, d), "votes": gov_svc.list_votes(s, d)}


def _export(content: bytes, media: str, name: str, fmt: str) -> Response:
    ext = "pdf" if fmt == "pdf" else "html"
    return Response(content, media_type=media,
                    headers={"Content-Disposition": f'{"attachment" if fmt == "pdf" else "inline"}; '
                                                    f'filename="{name}.{ext}"', "Cache-Control": "no-store"})


@router.get("/extensyvs/{extensyv_id}/minutes")
def minutes(extensyv_id: str, format: str = Query("pdf", pattern="^(pdf|html)$"), auth: Auth = Depends(auth_context),
            s: Session = Depends(get_session)):
    """Formal minutes. Participants, admins and auditors. Audited as minutes_exported."""
    from ..services import audit
    m = require_reader(s, extensyv_id, auth)
    content, media = minutes_svc.render_minutes(s, m, format)
    audit.record(auth.org.id, "minutes_exported", auth.user.id, target_id=extensyv_id, payload={"format": format})
    return _export(content, media, f"minutes-{extensyv_id}", format)


@router.get("/decisions/{decision_id}/resolution")
def resolution(decision_id: str, format: str = Query("pdf", pattern="^(pdf|html)$"),
               auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    """Written resolution for one decision. Same readers as the minutes. Audited as resolution_exported."""
    from ..services import audit
    d = _reader_access(s, decision_id, auth)
    content, media = minutes_svc.render_resolution(s, d, format)
    audit.record(auth.org.id, "resolution_exported", auth.user.id, target_id=decision_id,
                 payload={"format": format, "extensyv_id": d.extensyv_id})
    return _export(content, media, f"resolution-{decision_id}", format)


@router.get("/extensyvs/{extensyv_id}/decisions")
def list_decisions(extensyv_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    require_participant(s, extensyv_id, auth)
    from ..models import Decision

    rows = s.exec(select(Decision).where(Decision.extensyv_id == extensyv_id).order_by(Decision.created_at)).all()
    return [_out(s, d) for d in rows]


@router.post("/extensyvs/{extensyv_id}/decisions", status_code=201)
async def create_decision(extensyv_id: str, body: DecisionCreate, auth: Auth = Depends(auth_context),
                          rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    user = auth.user
    extensyv, _ = require_participant(s, extensyv_id, auth)
    d = svc.create_decision(s, extensyv, user.id, **body.model_dump())
    if extensyv.status == "running":
        await rt.orchestrator.start_decision(d.id)
    return _out(s, d)


@router.get("/decisions/{decision_id}")
def get_decision(decision_id: str, auth: Auth = Depends(auth_context), s: Session = Depends(get_session)):
    d = _check_access(s, decision_id, auth)
    out = _out(s, d)
    out["commitment"] = None
    c = s.exec(select(Commitment).where(Commitment.decision_id == d.id)).first()
    if c:
        out["commitment"] = {"id": c.id, "option_id": c.option_id, "summary": c.summary,
                             "committed_by": c.committed_by, "created_at": iso(c.created_at)}
    out["cards"] = [cards_svc.view(s, c) for c in s.exec(
        select(Card).where(Card.decision_id == d.id).order_by(Card.shown_at)).all()]
    return out


@router.get("/decisions/{decision_id}/messages")
def list_messages(decision_id: str, after_seq: int = Query(0, ge=0), auth: Auth = Depends(auth_context),
                  s: Session = Depends(get_session)):
    _check_access(s, decision_id, auth)
    rows = [m for m in msg_svc.list_messages(s, decision_id) if m.seq > after_seq]
    names = _names(s, {m.actor_id.removeprefix("agent:") for m in rows})
    return [message_out(m, names) for m in rows]


@router.get("/extensyvs/{extensyv_id}/messages")
def channel_messages(extensyv_id: str, after_seq: int = Query(0, ge=0), auth: Auth = Depends(auth_context),
                     s: Session = Depends(get_session)):
    """The whole channel (all decision threads), oldest first. Useful for replay."""
    require_participant(s, extensyv_id, auth)
    rows = s.exec(select(DeliberationMessage).where(
        DeliberationMessage.extensyv_id == extensyv_id, DeliberationMessage.visible == True,  # noqa: E712
        DeliberationMessage.seq > after_seq).order_by(DeliberationMessage.seq)).all()
    names = _names(s, {m.actor_id.removeprefix("agent:") for m in rows})
    return [message_out(m, names) for m in rows]


@router.post("/decisions/{decision_id}/messages", status_code=201)
async def post_message(decision_id: str, body: MessageIn, auth: Auth = Depends(auth_context),
                       rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    user = auth.user
    d = _check_access(s, decision_id, auth)
    if d.status in svc.FINAL:
        from ..services.errors import Conflict

        raise Conflict(f"Decision already {d.status}")
    msg = await msg_svc.post_human(rt, user_id=user.id, decision_id=decision_id, content=body.content, kind=body.kind)
    return message_out(msg, {user.id: user.name})


@router.post("/decisions/{decision_id}/takeover")
async def takeover(decision_id: str, auth: Auth = Depends(auth_context), rt: Runtime = Depends(runtime),
                   s: Session = Depends(get_session)):
    user = auth.user
    _check_access(s, decision_id, auth)
    d = await svc.takeover(rt, decision_id, user.id)
    return _out(s, d)


@router.post("/decisions/{decision_id}/resume")
async def resume(decision_id: str, auth: Auth = Depends(auth_context), rt: Runtime = Depends(runtime),
                 s: Session = Depends(get_session)):
    user = auth.user
    _check_access(s, decision_id, auth)
    d = await svc.resume(rt, decision_id, user.id)
    return _out(s, d)


@router.post("/decisions/{decision_id}/decide")
async def decide(decision_id: str, body: DecideIn, auth: Auth = Depends(auth_context), rt: Runtime = Depends(runtime),
                 s: Session = Depends(get_session)):
    """Direct decision by the decider (used after a takeover). Same checks as a card approval."""
    user = auth.user
    _check_access(s, decision_id, auth)
    d = await svc.commit(rt, decision_id=decision_id, user_id=user.id, option_id=body.option_id, note=body.note,
                         via="direct")
    return _out(s, d)


@router.post("/decisions/{decision_id}/signoffs", status_code=201)
async def signoff(decision_id: str, body: SignoffIn, auth: Auth = Depends(auth_context),
                  rt: Runtime = Depends(runtime), s: Session = Depends(get_session)):
    user = auth.user
    _check_access(s, decision_id, auth)
    row = await svc.signoff(rt, decision_id, user.id, body.role, body.note)
    return {"id": row.id, "role": row.role, "user_id": row.user_id, "note": row.note}