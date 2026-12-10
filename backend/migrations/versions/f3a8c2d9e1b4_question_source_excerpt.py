"""keep the facts of the report a question was written from

Revision ID: f3a8c2d9e1b4
Revises: e7f2a9c1d3b5
Create Date: 2026-12-10 18:00:00

Additive only. questions.source_excerpt holds the short excerpt of the news report (or other retrieved source) a
current-affairs question was written from, so the answer is assessed against what was reported rather than against
the model's older knowledge. Existing questions get an empty excerpt and are assessed as before.
"""
import sqlalchemy as sa
from alembic import op


revision = "f3a8c2d9e1b4"
down_revision = "e7f2a9c1d3b5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("questions") as batch:
        batch.add_column(sa.Column("source_excerpt", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("questions") as batch:
        batch.drop_column("source_excerpt")
