"""rename the product from Meenoe to Extensyv in the schema

Tables, columns, indexes, constraints and the global sequence that carry the old name are renamed. Row-level security
policies and grants follow the objects they are on. The database role (`meenoe_app` by default) is renamed to
`extensyv_app` when the old one exists and the new one does not.

Stored VALUES are not rewritten, on purpose: a ledger row is hashed over its field names and event type, so rewriting
them would make `verify` report every existing ledger as edited, and rewriting the hashes would be tampering. Sealed
data and issued agent tokens also depend on the old key labels. Upgrade a database that holds records you must keep
only after deciding what to do with them. A fresh database is not affected.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-03 09:00:00.000000
"""
from __future__ import annotations

import os

import sqlalchemy as sa
from alembic import op

revision = '0016'
down_revision = '0015'
branch_labels = None
depends_on = None

OLD, NEW = "meenoe", "extensyv"
LEGACY_ROLE = os.environ.get("MEENOE_APP_DB_ROLE", "meenoe_app")
APP_ROLE = os.environ.get("EXTENSYV_APP_DB_ROLE", "extensyv_app")


def _q(name: str) -> str:
    return op.get_bind().dialect.identifier_preparer.quote(name)


def _rename(old: str, new: str) -> None:
    """Rename every table, column, index, constraint and sequence whose name contains `old`, to the same name with `new`."""
    bind = op.get_bind()
    postgres = bind.dialect.name == "postgresql"
    insp = sa.inspect(bind)
    sw = lambda s: s.replace(old, new)  # noqa: E731

    tables = [t for t in insp.get_table_names() if t != "alembic_version"]
    indexes: dict[str, list[dict]] = {}
    uniques: dict[str, list[dict]] = {}
    columns: dict[str, list[str]] = {}
    for t in tables:
        indexes[t] = [i for i in insp.get_indexes(t) if i.get("name") and old in i["name"]]
        uniques[t] = [u for u in insp.get_unique_constraints(t) if u.get("name") and old in u["name"]]
        columns[t] = [c["name"] for c in insp.get_columns(t) if old in c["name"]]

    if not postgres:  # SQLite cannot rename an index: drop it now, create it under the new name at the end
        for t in tables:
            for i in indexes[t]:
                op.drop_index(i["name"], table_name=t)

    for t in tables:
        if old in t:
            op.rename_table(t, sw(t))
    for t in tables:
        for c in columns[t]:
            op.execute(f"ALTER TABLE {_q(sw(t))} RENAME COLUMN {_q(c)} TO {_q(sw(c))}")

    if postgres:
        rows = bind.execute(sa.text(
            "SELECT c.conname, r.relname FROM pg_constraint c JOIN pg_class r ON r.oid = c.conrelid "
            "WHERE r.relnamespace = current_schema()::regnamespace AND c.conname LIKE :p"), {"p": f"%{old}%"}).all()
        for conname, relname in rows:
            op.execute(f"ALTER TABLE {_q(relname)} RENAME CONSTRAINT {_q(conname)} TO {_q(sw(conname))}")
        for (name,) in bind.execute(sa.text(
                "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema() AND indexname LIKE :p"),
                {"p": f"%{old}%"}).all():
            op.execute(f"ALTER INDEX {_q(name)} RENAME TO {_q(sw(name))}")
        for (name,) in bind.execute(sa.text(
                "SELECT relname FROM pg_class WHERE relkind = 'S' AND relnamespace = current_schema()::regnamespace "
                "AND relname LIKE :p"), {"p": f"%{old}%"}).all():
            op.execute(f"ALTER SEQUENCE {_q(name)} RENAME TO {_q(sw(name))}")
    else:
        for t in tables:
            if uniques[t]:
                with op.batch_alter_table(sw(t)) as batch:
                    for u in uniques[t]:
                        batch.drop_constraint(u["name"], type_="unique")
                        batch.create_unique_constraint(sw(u["name"]), [sw(c) for c in u["column_names"]])
            for i in indexes[t]:
                op.create_index(sw(i["name"]), sw(t), [sw(c) for c in i["column_names"]], unique=bool(i.get("unique")))


def upgrade() -> None:
    _rename(OLD, NEW)
    if op.get_bind().dialect.name == "postgresql":
        op.execute(f"""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{LEGACY_ROLE}')
             AND NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}')
             AND '{LEGACY_ROLE}' <> session_user THEN
            ALTER ROLE {LEGACY_ROLE} RENAME TO {APP_ROLE};
          END IF;
        END $$;""")


def downgrade() -> None:
    # The role is not renamed back: the earlier migrations read the new role name from the environment as well.
    _rename(NEW, OLD)
