"""Server-side browser sessions (OWASP: random, hashed at rest, idle + absolute expiry, revocable)."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta

from sqlmodel import Session, select

from ..config import get_settings
from ..models import AuthSession
from ..util import random_token, sha256_hex, to_utc, utcnow

TOUCH_EVERY = timedelta(seconds=60)


@dataclass
class Issued:
    token: str
    session: AuthSession


def create(s: Session, user_id: str, org_id: str | None, *, method: str, ip: str | None = None,
           user_agent: str | None = None, id_token: str | None = None, absolute_hours: float | None = None) -> Issued:
    settings = get_settings()
    token = random_token(32)
    now = utcnow()
    row = AuthSession(id=sha256_hex(token), user_id=user_id, org_id=org_id, csrf_token=random_token(24),
                      auth_method=method, id_token=id_token, ip=ip, user_agent=(user_agent or "")[:300],
                      created_at=now, last_seen_at=now,
                      expires_at=now + timedelta(hours=absolute_hours or settings.session_absolute_hours))
    s.add(row)
    s.commit()
    return Issued(token, row)


def resolve(s: Session, token: str | None) -> AuthSession | None:
    """The live session for a cookie value, or None. Enforces revocation, absolute and idle expiry."""
    if not token or len(token) > 200:
        return None
    row = s.get(AuthSession, sha256_hex(token))
    if not row or row.revoked_at is not None:
        return None
    now = utcnow()
    idle = timedelta(minutes=get_settings().session_idle_minutes)
    if to_utc(row.expires_at) <= now or to_utc(row.last_seen_at) + idle <= now:
        return None
    if now - to_utc(row.last_seen_at) >= TOUCH_EVERY:
        row.last_seen_at = now
        s.add(row)
        s.commit()
    return row


def revoke(s: Session, row: AuthSession) -> None:
    if row.revoked_at is None:
        row.revoked_at = utcnow()
        s.add(row)
        s.commit()


def revoke_user(s: Session, user_id: str, org_id: str | None = None) -> int:
    q = select(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
    if org_id:
        q = q.where(AuthSession.org_id == org_id)
    rows = s.exec(q).all()
    now = utcnow()
    for r in rows:
        r.revoked_at = now
        s.add(r)
    s.commit()
    return len(rows)


def purge_expired(s: Session) -> int:
    """Housekeeping: delete sessions that ended more than a day ago."""
    cutoff = utcnow() - timedelta(days=1)
    rows = s.exec(select(AuthSession).where(AuthSession.expires_at < cutoff)).all()
    for r in rows:
        s.delete(r)
    s.commit()
    return len(rows)
