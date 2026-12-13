"""presence analyses: camera coaching per answer

Revision ID: d8b3e5f1a2c6
Revises: c4f2a9d7e3b1
Create Date: 2026-12-13 21:00:00

Additive only: a new table, one row per answer given with the camera on. The numbers are measured in the
candidate's browser; no video is stored. Existing answers have no row.
"""
import sqlalchemy as sa
from alembic import op


revision = "d8b3e5f1a2c6"
down_revision = "c4f2a9d7e3b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "presence_analyses",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("response_id", sa.String(length=36), sa.ForeignKey("interview_responses.id", ondelete="CASCADE"),
                  nullable=False, unique=True),
        sa.Column("seconds", sa.Float(), nullable=False, server_default="0"),
        sa.Column("face_visible", sa.Float(), nullable=True),
        sa.Column("other_person", sa.Float(), nullable=True),
        sa.Column("eye_contact", sa.Float(), nullable=True),
        sa.Column("looking_down", sa.Float(), nullable=True),
        sa.Column("head_movement", sa.Float(), nullable=True),
        sa.Column("upright", sa.Float(), nullable=True),
        sa.Column("gesturing", sa.Float(), nullable=True),
        sa.Column("face_touches", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("smiling", sa.Float(), nullable=True),
        sa.Column("brow_tension", sa.Float(), nullable=True),
        sa.Column("feedback", sa.Text(), nullable=False, server_default=""),
    )


def downgrade() -> None:
    op.drop_table("presence_analyses")
