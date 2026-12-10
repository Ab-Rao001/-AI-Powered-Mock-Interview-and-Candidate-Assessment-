"""background question writing and terms acceptance

Revision ID: e7f2a9c1d3b5
Revises: c4d8e2f1a7b3
Create Date: 2026-12-10 12:00:00

Additive only. interviews.questions_status is "writing" while the AI writes the rest of an interview's
questions in the background, otherwise "ready". users.terms_version records which version of the Terms and
Privacy Policy the account accepted, and when; existing accounts are asked to accept on their next visit.
"""
import sqlalchemy as sa
from alembic import op


revision = "e7f2a9c1d3b5"
down_revision = "c4d8e2f1a7b3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("interviews") as batch:
        batch.add_column(sa.Column("questions_status", sa.String(20), nullable=False, server_default="ready"))
    with op.batch_alter_table("users") as batch:
        batch.add_column(sa.Column("terms_version", sa.String(20), nullable=False, server_default=""))
        batch.add_column(sa.Column("terms_accepted_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch:
        batch.drop_column("terms_accepted_at")
        batch.drop_column("terms_version")
    with op.batch_alter_table("interviews") as batch:
        batch.drop_column("questions_status")
