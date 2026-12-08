"""resume analysis role_fit (trained CV classifier output)

Revision ID: b7c3e91a4d20
Revises: dba724c19be9
Create Date: 2026-12-08 22:40:00
"""
import sqlalchemy as sa
from alembic import op

revision = "b7c3e91a4d20"
down_revision = "dba724c19be9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("resume_analyses") as batch:
        batch.add_column(sa.Column("role_fit", sa.Text(), nullable=False, server_default="{}"))


def downgrade() -> None:
    with op.batch_alter_table("resume_analyses") as batch:
        batch.drop_column("role_fit")
