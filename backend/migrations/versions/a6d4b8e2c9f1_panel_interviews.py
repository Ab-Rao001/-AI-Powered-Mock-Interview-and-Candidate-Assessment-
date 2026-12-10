"""panel interviews: the interview's format and the panel member who asks each question

Revision ID: a6d4b8e2c9f1
Revises: f3a8c2d9e1b4
Create Date: 2026-12-10 20:00:00

Additive only. interviews.interview_format is "single" (one interviewer, as before) or "panel" (several members
taking turns, with cross-questions). questions.panelist names the member who asks a question in a panel interview.
Existing interviews become "single" and their questions have no panelist, so they behave exactly as before.
"""
import sqlalchemy as sa
from alembic import op


revision = "a6d4b8e2c9f1"
down_revision = "f3a8c2d9e1b4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("interviews") as batch:
        batch.add_column(sa.Column("interview_format", sa.String(length=20), nullable=False, server_default="single"))
    with op.batch_alter_table("questions") as batch:
        batch.add_column(sa.Column("panelist", sa.String(length=30), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("questions") as batch:
        batch.drop_column("panelist")
    with op.batch_alter_table("interviews") as batch:
        batch.drop_column("interview_format")
