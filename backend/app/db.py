"""Engine and session handling. PostgreSQL in production (migrated by Alembic), SQLite for development and tests."""
from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import Sequence, event, text
from sqlalchemy.engine import Connection, Engine
from sqlmodel import Session, SQLModel, create_engine, select

from .config import get_settings

_engine: Engine | None = None

# One global, gap-tolerant, monotonic sequence orders messages and ledger events across processes.
GLOBAL_SEQ = Sequence("extensyv_global_seq", metadata=SQLModel.metadata)


def normalise_url(url: str) -> str:
    """`postgresql://` means psycopg 3 here (the driver we ship)."""
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


def configure(db_url: str | None = None) -> Engine:
    """(Re)create the engine. Tests call this with a temporary file."""
    global _engine
    settings = get_settings()
    url = normalise_url(db_url or settings.db_url)
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 30}
    else:
        kwargs.update(pool_size=settings.db_pool_size, max_overflow=settings.db_pool_size, pool_recycle=1800)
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


def allocate_seq(conn: Connection) -> int:
    """Next value of the global sequence, inside the caller's transaction."""
    if conn.dialect.name == "postgresql":
        return int(conn.execute(text("SELECT nextval('extensyv_global_seq')")).scalar_one())
    return int(conn.execute(text("UPDATE counters SET value = value + 1 WHERE name = 'seq' RETURNING value"))
               .scalar_one())


def _ensure_counter(conn: Connection) -> None:
    if conn.dialect.name != "postgresql":
        conn.execute(text("INSERT INTO counters (name, value) SELECT 'seq', 0 "
                          "WHERE NOT EXISTS (SELECT 1 FROM counters WHERE name = 'seq')"))


def _sql_literal(value: object) -> str:
    import json
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return repr(value)
    text_value = value if isinstance(value, str) else json.dumps(value, default=str)
    return "'" + text_value.replace("'", "''") + "'"
def add_missing_columns(engine: Engine) -> list[str]:
    """Development databases are built without migrations, so a column added to a model after the database was created is
    missing from it. Add those columns, filled with the model's own default, and say which. Only ever adds; never in production,
    where Alembic does this."""
    from sqlalchemy import inspect
    from sqlalchemy.schema import CreateColumn
    insp = inspect(engine)
    classes = {m.local_table.name: m.class_ for m in SQLModel._sa_registry.mappers if hasattr(m.class_, "model_fields")}  # noqa: SLF001
    added: list[str] = []
    with engine.begin() as conn:
        for table in SQLModel.metadata.sorted_tables:
            if not insp.has_table(table.name):
                continue
            have = {c["name"] for c in insp.get_columns(table.name)}
            for col in table.columns:
                if col.name in have:
                    continue
                field = getattr(classes.get(table.name), "model_fields", {}).get(col.name)
                default = None
                if field is not None:
                    default = field.default_factory() if field.default_factory is not None else field.default
                    if repr(default) in ("PydanticUndefined", "Ellipsis"):
                        default = None
                ddl = str(CreateColumn(col).compile(dialect=engine.dialect))
                if not col.nullable and default is not None:
                    ddl += f" DEFAULT {_sql_literal(default)}"
                elif not col.nullable:
                    ddl = ddl.replace("NOT NULL", "").strip()  # no default to fill existing rows with: allow NULL
                conn.exec_driver_sql(f'ALTER TABLE "{table.name}" ADD COLUMN {ddl}')
                added.append(f"{table.name}.{col.name}")
    return added
def init_db() -> None:
    """Development and tests create the schema directly; production runs `alembic upgrade head` instead."""
    from . import models  # noqa: F401  (register tables)

    engine = get_engine()
    from sqlalchemy import inspect
    insp = inspect(engine)
    if insp.has_table("users") and "email" not in {c["name"] for c in insp.get_columns("users")}:
        raise RuntimeError(f"The database at {engine.url} was created by Extensyv v0.1 (no accounts or organizations). "
                           "Delete it (development data only) or start with `scripts/dev.ps1 -Demo` / `make demo`.")
    if get_settings().env != "production":
        SQLModel.metadata.create_all(engine)
        for name in add_missing_columns(engine):
            logging.getLogger("extensyv.db").info("development database: added the column %s", name)  # info: a warning on stderr stops scripts that run with errors fatal
    with engine.begin() as conn:
        _ensure_counter(conn)
    if get_settings().env != "production":
        # development databases are built without migrations, so do here what migration 0004 does in production
        from .services import audit, chain
        with Session(engine) as s:
            chain.anchor_missing_heads(s)
        audit.register_missing_extensyvs()


def check_db() -> None:
    with Session(get_engine()) as s:
        s.exec(select(1)).one()


@contextmanager
def session_scope() -> Iterator[Session]:
    """A session that stays usable after commit (objects are not expired)."""
    with Session(get_engine(), expire_on_commit=False) as s:
        yield s


def get_session() -> Iterator[Session]:
    with session_scope() as s:
        yield s


def _register_seq_listeners() -> None:
    from .models import DeliberationMessage

    @event.listens_for(DeliberationMessage, "before_insert")
    def _seq(mapper, connection, target):  # noqa: ANN001, ARG001
        if target.seq is None:
            target.seq = allocate_seq(connection)


_register_seq_listeners()

from . import tenancy  # noqa: E402,F401  (registers the RLS tenant listener)
