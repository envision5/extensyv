"""Engine and session handling (sync SQLModel over SQLite; swap the URL for Postgres later)."""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import event, func
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine, select

from .config import get_settings
from .util import seed_sequence

_engine: Engine | None = None


def configure(db_url: str | None = None) -> Engine:
    """(Re)create the engine. Tests call this with a temporary file."""
    global _engine
    url = db_url or get_settings().db_url
    kwargs: dict = {}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    engine = create_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    _engine = engine
    return engine


def get_engine() -> Engine:
    return _engine or configure()


def init_db() -> None:
    from . import models  # noqa: F401  (register tables)

    SQLModel.metadata.create_all(get_engine())
    with Session(get_engine()) as s:
        highest = 0
        for table in (models.LedgerEvent, models.DeliberationMessage):
            highest = max(highest, s.exec(select(func.max(table.seq))).one() or 0)
        seed_sequence(highest)


@contextmanager
def session_scope() -> Iterator[Session]:
    """A session that stays usable after commit (objects are not expired)."""
    with Session(get_engine(), expire_on_commit=False) as s:
        yield s


def get_session() -> Iterator[Session]:
    with session_scope() as s:
        yield s
