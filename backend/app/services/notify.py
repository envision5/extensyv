"""Transactional e-mail through an outbox table. Writers only insert rows; a worker delivers them with retries."""
from __future__ import annotations

import asyncio
import logging
import smtplib
from datetime import timedelta
from email.message import EmailMessage
from typing import TYPE_CHECKING

from sqlalchemy import update
from sqlmodel import select

from ..config import get_settings
from ..db import session_scope
from ..models import EmailOutbox, User
from ..util import to_utc, utcnow

if TYPE_CHECKING:  # pragma: no cover
    from ..models import Organization

log = logging.getLogger("extensyv.email")
MAX_ATTEMPTS = 6


def enqueue(to_email: str | None, subject: str, body: str, org_id: str | None = None) -> None:
    if not to_email or get_settings().email_backend == "none":
        return
    with session_scope() as s:
        s.add(EmailOutbox(org_id=org_id, to_email=to_email, subject=subject[:200], body=body))
        s.commit()


def _link(path: str) -> str:
    return get_settings().public_url.rstrip("/") + path


# ----------------------------------------------------------------------------------------------- templates
def org_invitation(org: "Organization", user: User, inviter: User | None) -> None:
    who = inviter.name if inviter else "An administrator"
    enqueue(user.email, f"You're invited to {org.name} on Extensyv",
            f"{who} invited you to join {org.name} on Extensyv.\n\nSign in with your work account to accept:\n"
            f"{_link('/')}\n", org.id)


def extensyv_invitation(org_id: str, user_id: str, extensyv_title: str, extensyv_id: str, inviter_name: str) -> None:
    with session_scope() as s:
        user = s.get(User, user_id)
    if user:
        enqueue(user.email, f"Set your mandate: {extensyv_title}",
                f"{inviter_name} added you to \"{extensyv_title}\".\nTell your agent what matters to you and lock "
                f"your mandate before it starts:\n{_link(f'/extensyvs/{extensyv_id}/mandate')}\n", org_id)


def card_waiting(org_id: str, user_id: str, decision_title: str) -> None:
    from ..pings.prefs import has_custom  # their own ladder decides when e-mail goes out
    if org_id and has_custom(org_id, user_id):
        return
    with session_scope() as s:
        user = s.get(User, user_id)
    if user and user.status == "active":
        enqueue(user.email, f"A decision needs you: {decision_title}",
                f"The agents have prepared a decision card for \"{decision_title}\".\n"
                f"Review it in your inbox:\n{_link('/inbox')}\n", org_id)


# ----------------------------------------------------------------------------------------------- delivery
def _send_smtp(msg: EmailMessage) -> None:
    st = get_settings()
    with smtplib.SMTP(st.smtp_host, st.smtp_port, timeout=20) as smtp:
        if st.smtp_starttls:
            smtp.starttls()
        if st.smtp_username:
            smtp.login(st.smtp_username, st.smtp_password)
        smtp.send_message(msg)


def _deliver(row: EmailOutbox) -> None:
    st = get_settings()
    if st.email_backend == "console":
        log.info("email to=%s subject=%r\n%s", row.to_email, row.subject, row.body)
        return
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = st.email_from, row.to_email, row.subject
    msg.set_content(row.body)
    _send_smtp(msg)


async def deliver_pending(limit: int = 20) -> int:
    """Claim and send queued e-mails. Safe to run on several workers (claims are conditional updates)."""
    now = utcnow()
    with session_scope() as s:
        stale = now - timedelta(minutes=5)
        rows = s.exec(select(EmailOutbox).where(EmailOutbox.status == "queued").order_by(EmailOutbox.created_at)
                      .limit(limit)).all()
        # also retry rows stuck in "sending" (worker died mid-send)
        rows += s.exec(select(EmailOutbox).where(EmailOutbox.status == "sending").limit(limit)).all()
        ids = [r.id for r in rows if r.status == "queued" or to_utc(r.created_at) < stale]
    sent = 0
    for oid in ids:
        with session_scope() as s:
            claimed = s.execute(update(EmailOutbox).where(EmailOutbox.id == oid, EmailOutbox.status.in_(
                ["queued", "sending"])).values(status="sending", attempts=EmailOutbox.attempts + 1)).rowcount
            s.commit()
            row = s.get(EmailOutbox, oid) if claimed else None
        if not row:
            continue
        try:
            await asyncio.to_thread(_deliver, row)
            status, err = "sent", None
            sent += 1
        except Exception as e:  # noqa: BLE001
            log.warning("email %s failed: %s", oid, e)
            status, err = ("failed" if row.attempts >= MAX_ATTEMPTS else "queued"), str(e)[:500]
        with session_scope() as s:
            r = s.get(EmailOutbox, oid)
            r.status, r.last_error = status, err
            if status == "sent":
                r.sent_at = utcnow()
            s.add(r)
            s.commit()
    return sent
