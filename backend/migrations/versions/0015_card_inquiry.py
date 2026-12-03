"""card inquiries: the conversation a person has with Meenoe's clerk before answering a card (card_inquiries)
The transcript is sealed with the person's own key. Only counts are in the clear. Row-level security in the style of
0002 and 0004, so one tenant's conversations are invisible to another.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-02 16:20:00.000000
"""
from __future__ import annotations

import os

import sqlalchemy as sa
import sqlmodel
from alembic import op

import app.models.base

revision = '0015'
down_revision = '0014'
branch_labels = None
depends_on = None

TABLES = ["card_inquiries"]
BYPASS = "current_setting('app.bypass_rls', true) = 'on'"
TENANT = "current_setting('app.org_id', true)"
APP_ROLE = os.environ.get("EXTENSYV_APP_DB_ROLE", "extensyv_app")


def _rls_up() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for table in TABLES:
        rule = f"{BYPASS} OR org_id = {TENANT}"
        op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_isolation ON {table} USING ({rule}) WITH CHECK ({rule})")
    op.execute(f"""
    DO $$ BEGIN
      IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
        GRANT SELECT, INSERT, UPDATE, DELETE ON {", ".join(TABLES)} TO {APP_ROLE};
      END IF;
    END $$;""")


def _rls_down() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for table in TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {table}")
        op.execute(f"ALTER TABLE {table} DISABLE ROW LEVEL SECURITY")


def upgrade() -> None:
    op.create_table('card_inquiries',
    sa.Column('id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('org_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('meenoe_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('card_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('decision_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('user_id', sqlmodel.sql.sqltypes.AutoString(), nullable=False),
    sa.Column('turn_count', sa.Integer(), nullable=False),
    sa.Column('transcript_sealed', sa.JSON(), nullable=True),
    sa.Column('created_at', app.models.base.UTCDateTime(), nullable=False),
    sa.Column('updated_at', app.models.base.UTCDateTime(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('card_id', 'user_id', name='uq_card_inquiry_card_user')
    )
    with op.batch_alter_table('card_inquiries', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_card_inquiries_card_id'), ['card_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_card_inquiries_decision_id'), ['decision_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_card_inquiries_meenoe_id'), ['meenoe_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_card_inquiries_org_id'), ['org_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_card_inquiries_user_id'), ['user_id'], unique=False)

    _rls_up()


def downgrade() -> None:
    _rls_down()
    with op.batch_alter_table('card_inquiries', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_card_inquiries_user_id'))
        batch_op.drop_index(batch_op.f('ix_card_inquiries_org_id'))
        batch_op.drop_index(batch_op.f('ix_card_inquiries_meenoe_id'))
        batch_op.drop_index(batch_op.f('ix_card_inquiries_decision_id'))
        batch_op.drop_index(batch_op.f('ix_card_inquiries_card_id'))

    op.drop_table('card_inquiries')
