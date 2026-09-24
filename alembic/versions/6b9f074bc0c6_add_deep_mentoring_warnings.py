"""add deep_mentoring_warnings

Revision ID: 6b9f074bc0c6
Revises: bf51a19fa6e8
Create Date: 2026-09-23

Phase 2 step (c): the database-backed workbook export needs a
Warnings sheet, and Phase 1's warnings (filename_mismatch,
group_inference_disagreement - matcher.py's MatchOutcome.warnings)
were never persisted; attendance_import.py only returned them in its
response dict. This table stores them per (group, scheduled_session),
informational only - never "resolved" like a review row, since
nothing needs to act on one.

Replaced wholesale on every upload for that session (delete then
re-insert), same as Phase 1's workbook always regenerates from
scratch - a warning is a function of the current Zoom file and
current roster state, not something to accumulate history for.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '6b9f074bc0c6'
down_revision: Union[str, Sequence[str], None] = 'bf51a19fa6e8'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    op.create_table(
        "deep_mentoring_warnings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("scheduled_session_id", sa.Integer(), nullable=True),
        sa.Column("type", sa.String(50), nullable=False),
        sa.Column("detail", sa.String(1000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["group_id"], ["groups.id"],
            name="fk_deep_mentoring_warnings_group_id",
        ),
        sa.ForeignKeyConstraint(
            ["scheduled_session_id"], ["scheduled_sessions.id"],
            name="fk_deep_mentoring_warnings_scheduled_session_id",
        ),
    )
    op.create_index(
        "ix_deep_mentoring_warnings_group_id",
        "deep_mentoring_warnings", ["group_id"],
    )
    op.create_index(
        "ix_deep_mentoring_warnings_scheduled_session_id",
        "deep_mentoring_warnings", ["scheduled_session_id"],
    )


def downgrade() -> None:

    op.drop_index(
        "ix_deep_mentoring_warnings_scheduled_session_id",
        table_name="deep_mentoring_warnings",
    )
    op.drop_index(
        "ix_deep_mentoring_warnings_group_id",
        table_name="deep_mentoring_warnings",
    )
    op.drop_table("deep_mentoring_warnings")
