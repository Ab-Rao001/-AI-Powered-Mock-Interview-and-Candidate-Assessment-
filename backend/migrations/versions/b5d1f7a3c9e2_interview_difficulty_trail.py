"""interview difficulty trail: adaptive difficulty records each change of target difficulty

Revision ID: b5d1f7a3c9e2
Revises: e2a7c9b4d1f3
Create Date: 2026-12-13 23:30:00

Additive only: one text column defaulting to "[]"; existing interviews keep an empty trail (not adapted).
"""
import sqlalchemy as sa
from alembic import op


revision = "b5d1f7a3c9e2"
down_revision = "e2a7c9b4d1f3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("interviews") as batch:
        batch.add_column(sa.Column("difficulty_trail", sa.Text(), nullable=False, server_default="[]"))


def downgrade() -> None:
    with op.batch_alter_table("interviews") as batch:
        batch.drop_column("difficulty_trail")
