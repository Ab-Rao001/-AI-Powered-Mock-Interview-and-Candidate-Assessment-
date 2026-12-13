"""interview experience level: the candidate's level shapes the questions

Revision ID: e2a7c9b4d1f3
Revises: d8b3e5f1a2c6
Create Date: 2026-12-13 23:00:00

Additive only: one column with an empty default; existing interviews keep "" (level not given).
"""
import sqlalchemy as sa
from alembic import op


revision = "e2a7c9b4d1f3"
down_revision = "d8b3e5f1a2c6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("interviews") as batch:
        batch.add_column(sa.Column("experience_level", sa.String(length=50), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("interviews") as batch:
        batch.drop_column("experience_level")
