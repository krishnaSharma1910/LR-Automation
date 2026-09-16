"""add graph meeting columns to scheduled_sessions

Item A of the Graph-direct meeting creation work
(ARCHITECTURE_CONTRACT.md clause 7): POST /sessions/{id}/meeting
(lr/api/routers/graph_meetings.py) creates a Teams meeting via
Microsoft Graph and stores the result here. Four nullable columns -
nullable because every existing row (and every row created before
this endpoint is called on it) has none of these yet:

  graph_event_id            - Graph's calendar event id
  graph_online_meeting_id   - Teams' onlineMeeting resource id, used
                               later by attendance retrieval (still
                               spec-only, not built). Can be null
                               even on a successful creation: Graph
                               resolves it via a follow-up lookup on
                               joinUrl that can lag briefly, and a
                               retry must not treat that lag as
                               "not created yet" - see
                               graph_meeting_service.py's idempotency
                               check, which keys on graph_event_id
                               instead, since that one is always
                               present the moment Graph returns 2xx.
  graph_join_url            - what a participant actually clicks
  graph_ical_uid            - Graph's cross-client meeting identity

Both ids get a unique constraint: defense-in-depth so two rows can
never end up pointing at the same Graph meeting, on top of the
service-layer row-locked idempotency check. Nulls don't collide with
each other under a Postgres unique constraint, so this doesn't block
multiple rows from having no online_meeting_id yet.

Revision ID: dec0e834b106
Revises: a3c6e9f2b7d5
Create Date: 2026-09-16

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'dec0e834b106'
down_revision: Union[str, Sequence[str], None] = 'a3c6e9f2b7d5'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("scheduled_sessions") as batch_op:
        batch_op.add_column(sa.Column('graph_event_id', sa.String(255), nullable=True))
        batch_op.add_column(
            sa.Column('graph_online_meeting_id', sa.String(255), nullable=True)
        )
        batch_op.add_column(sa.Column('graph_join_url', sa.String(2048), nullable=True))
        batch_op.add_column(sa.Column('graph_ical_uid', sa.String(255), nullable=True))
        batch_op.create_unique_constraint(
            'uq_scheduled_sessions_graph_event_id', ['graph_event_id']
        )
        batch_op.create_unique_constraint(
            'uq_scheduled_sessions_graph_online_meeting_id', ['graph_online_meeting_id']
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("scheduled_sessions") as batch_op:
        batch_op.drop_constraint(
            'uq_scheduled_sessions_graph_online_meeting_id', type_='unique'
        )
        batch_op.drop_constraint('uq_scheduled_sessions_graph_event_id', type_='unique')
        batch_op.drop_column('graph_ical_uid')
        batch_op.drop_column('graph_join_url')
        batch_op.drop_column('graph_online_meeting_id')
        batch_op.drop_column('graph_event_id')
