"""reserved entries: the "never without me" lists
A person's own list, and the organization's rules and relaxations of shipped classes (see app/reserved). Soft-deleted
(`removed_at`) so the audit log can show what was in force at any past moment. Personal rules in words are sealed with
the author's key. Row-level security in the style of 0002 and 0004.
Revision ID: 0005
Revises: 0004
Create Date: 2026-11-26 09:00:00.000000
"""
from __future__ import annotations
import os
import sqlalchemy as sa
import sqlmodel
from alembic import op
import app.models.base
revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None
BYPASS = "current_setting('app.bypass_rls', true) = 'on'"
TENANT = "current_setting('app.org_id', true)"
APP_ROLE = os.environ.get("EXTENSYV_APP_DB_ROLE", "extensyv_app")
def upgrade() -> None:
    op.create_table('reserved_entries',
    sa.Column('id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('org_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('tier', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('user_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    sa.Column('effect', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('class_id', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    sa.Column('rule_text', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    sa.Column('rule_sealed', sa.JSON(), nullable=True),
    sa.Column('created_by', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
    sa.Column('removed_at', app.models.base.UTCDateTime(), nullable=True),
    sa.Column('removed_by', sqlmodel.sql.sqltypes.AutoString(), nullable=True),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('reserved_entries', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_reserved_entries_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_reserved_entries_tier'), ['tier'], unique=False)
        batch_op.create_index(batch_op.f('ix_reserved_entries_user_id'), ['user_id'], unique=False)
    if op.get_bind().dialect.name == "postgresql":
        rule = f"{BYPASS} OR org_id = {TENANT}"
        op.execute("ALTER TABLE reserved_entries ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_isolation ON reserved_entries USING ({rule}) WITH CHECK ({rule})")
        # rows are soft-deleted (UPDATE); a person's erasure deletes their personal rows
        op.execute(f"""
        DO $$ BEGIN
          IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
            GRANT SELECT, INSERT, UPDATE, DELETE ON reserved_entries TO {APP_ROLE};
          END IF;
        END $$;""")
def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON reserved_entries")
        op.execute("ALTER TABLE reserved_entries DISABLE ROW LEVEL SECURITY")
    with op.batch_alter_table('reserved_entries', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_reserved_entries_user_id'))
        batch_op.drop_index(batch_op.f('ix_reserved_entries_tier'))
        batch_op.drop_index(batch_op.f('ix_reserved_entries_org_id'))
    op.drop_table('reserved_entries')
