"""voice delivery: loudness and pitch variation of spoken answers

Revision ID: c4f2a9d7e3b1
Revises: a6d4b8e2c9f1
Create Date: 2026-12-13 18:00:00

Additive only. speech_analyses gets the speech loudness (dBFS) and pitch variation (semitones) measured in the
browser, and the feedback written from them. Existing rows have no measurement (NULL) and empty feedback.
"""
import sqlalchemy as sa
from alembic import op


revision = "c4f2a9d7e3b1"
down_revision = "a6d4b8e2c9f1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("speech_analyses") as batch:
        batch.add_column(sa.Column("volume_db", sa.Float(), nullable=True))
        batch.add_column(sa.Column("pitch_variation", sa.Float(), nullable=True))
        batch.add_column(sa.Column("voice_feedback", sa.Text(), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("speech_analyses") as batch:
        batch.drop_column("voice_feedback")
        batch.drop_column("pitch_variation")
        batch.drop_column("volume_db")
