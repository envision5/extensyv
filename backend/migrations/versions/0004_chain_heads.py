"""chain heads: anchor the newest event of every ledger and audit chain

Deleting the newest events of a hash chain leaves a chain that is still internally consistent. `chain_heads` records
the length and head hash of each chain with a keyed MAC, written in the same transaction as every append, so
`verify` can tell. Existing chains are anchored here from their current tail.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-25 14:30:00.000000
"""
from __future__ import annotations

import os

import sqlalchemy as sa
import sqlmodel
from alembic import op

import app.models.base

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None

BYPASS = "current_setting('app.bypass_rls', true) = 'on'"
TENANT = "current_setting('app.org_id', true)"
APP_ROLE = os.environ.get("EXTENSYV_APP_DB_ROLE", "extensyv_app")


def _backfill() -> None:
    """Anchor each existing chain from its current tail (trust on first use, at migration time)."""
    from app.crypto import keyring

    bind = op.get_bind()
    heads = sa.table("chain_heads", sa.column("chain_key"), sa.column("org_id"), sa.column("length"),
                     sa.column("head_hash"), sa.column("mac"), sa.column("updated_at"))
    now = sa.func.current_timestamp()
    chains = [("ledger", "ledgerevent", "meenoe_id"), ("audit", "audit_events", "org_id")]
    for prefix, table, column in chains:
        for ident, org_id, count in bind.execute(
                sa.text(f"SELECT {column}, MAX(org_id), COUNT(*) FROM {table} GROUP BY {column}")).all():
            head = bind.execute(sa.text(f"SELECT hash FROM {table} WHERE {column} = :i ORDER BY seq DESC LIMIT 1"),
                                {"i": ident}).scalar()
            key = f"{prefix}:{ident}"
            bind.execute(sa.insert(heads).values(
                chain_key=key, org_id=org_id, length=count, head_hash=head,
                mac=keyring().mac(f"{key}|{count}|{head}"), updated_at=now))


def upgrade() -> None:
    op.create_table('chain_heads',
    sa.Column('chain_key', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('org_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('length', sa.Integer(), nullable=False),
    sa.Column('head_hash', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('mac', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
    sa.PrimaryKeyConstraint('chain_key')
    )
    with op.batch_alter_table('chain_heads', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_chain_heads_org_id'), ['org_id'], unique=False)

    _backfill()

    if op.get_bind().dialect.name == "postgresql":
        rule = f"{BYPASS} OR org_id = {TENANT}"
        op.execute("ALTER TABLE chain_heads ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_isolation ON chain_heads USING ({rule}) WITH CHECK ({rule})")
        # rewritten on every append, so unlike the events it needs UPDATE; it is never deleted by the app except
        # when a whole Meenoe is purged
        op.execute(f"""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON chain_heads TO {APP_ROLE};
          END IF;
        END $$;""")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON chain_heads")
        op.execute("ALTER TABLE chain_heads DISABLE ROW LEVEL SECURITY")
    with op.batch_alter_table('chain_heads', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_chain_heads_org_id'))
    op.drop_table('chain_heads')
