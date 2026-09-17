"""add graph_attendance_raw

Item D of the Graph-direct work (ARCHITECTURE_CONTRACT.md), now built:
retains the raw Microsoft Graph attendance-report response so the
matching ladder (TeamsParser -> AttendanceMapper -> EmailReconciliation
-> NameReconciliation) can be re-run without re-fetching from Graph.

A dedicated table, not a column on scheduled_sessions: a meeting's
attendance report can legitimately be fetched more than once (Graph
reports can take time to finalize after a session ends), so this is a
1:many history, not a single value a re-fetch would silently clobber -
same reasoning UnmatchedAttendee already applies for keeping a
different concept in its own table.

This is the first JSON column in the schema - nothing to follow
precedent from, so plain sa.JSON (portable across SQLite and Postgres)
rather than a Postgres-only JSONB.

Revision ID: 8d2b85111045
Revises: dec0e834b106
Create Date: 2026-09-17

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = '8d2b85111045'
down_revision: Union[str, Sequence[str], None] = 'dec0e834b106'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'graph_attendance_raw',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('scheduled_session_id', sa.Integer(), nullable=False),
        sa.Column('graph_online_meeting_id', sa.String(length=255), nullable=False),
        sa.Column('graph_report_id', sa.String(length=255), nullable=False),
        sa.Column('fetched_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('raw_response', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['scheduled_session_id'], ['scheduled_sessions.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_graph_attendance_raw_scheduled_session_id',
        'graph_attendance_raw', ['scheduled_session_id'],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        'ix_graph_attendance_raw_scheduled_session_id',
        table_name='graph_attendance_raw',
    )
    op.drop_table('graph_attendance_raw')
