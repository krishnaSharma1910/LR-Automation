"""add roster snapshot lifecycle state and events

Revision ID: 074bc2ce8069
Revises: 2a9cb171ed96
Create Date: 2026-08-27 12:13:58.862470

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '074bc2ce8069'
down_revision: Union[str, Sequence[str], None] = '2a9cb171ed96'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('reporting_cycle_snapshot_events',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('reporting_cycle_id', sa.Integer(), nullable=False),
    sa.Column('event_type', sa.String(length=20), nullable=False),
    sa.Column('snapshot_version', sa.Integer(), nullable=False),
    sa.Column('actor', sa.String(length=255), nullable=False),
    sa.Column('reason', sa.String(length=1000), nullable=True),
    sa.Column('participant_count', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['reporting_cycle_id'], ['reporting_cycles.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_reporting_cycle_snapshot_events_reporting_cycle_id'), 'reporting_cycle_snapshot_events', ['reporting_cycle_id'], unique=False)

    # batch_alter_table: SQLite has no native ALTER for dropping/
    # adding a constraint (only Postgres does) - batch mode handles
    # both transparently, emitting plain ALTER TABLE statements on
    # Postgres and a copy-and-move rebuild on SQLite (used by the
    # sandbox). Needed here because this migration both adds a
    # column AND replaces a unique constraint on the same table.
    with op.batch_alter_table('reporting_cycle_participants') as batch_op:
        batch_op.add_column(
            sa.Column('snapshot_version', sa.Integer(), server_default='1', nullable=False)
        )
        batch_op.drop_constraint('uq_reporting_cycle_participant', type_='unique')
        batch_op.create_unique_constraint(
            'uq_reporting_cycle_participant_version',
            ['reporting_cycle_id', 'participant_id', 'snapshot_version'],
        )

    op.add_column('reporting_cycles', sa.Column('snapshot_status', sa.String(length=20), server_default='none', nullable=False))
    op.add_column('reporting_cycles', sa.Column('latest_snapshot_version', sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('reporting_cycles', 'latest_snapshot_version')
    op.drop_column('reporting_cycles', 'snapshot_status')

    with op.batch_alter_table('reporting_cycle_participants') as batch_op:
        batch_op.drop_constraint('uq_reporting_cycle_participant_version', type_='unique')
        batch_op.create_unique_constraint(
            'uq_reporting_cycle_participant',
            ['reporting_cycle_id', 'participant_id'],
        )
        batch_op.drop_column('snapshot_version')

    op.drop_index(op.f('ix_reporting_cycle_snapshot_events_reporting_cycle_id'), table_name='reporting_cycle_snapshot_events')
    op.drop_table('reporting_cycle_snapshot_events')
