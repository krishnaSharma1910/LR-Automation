"""add reconciliation review queue fields to unmatched_attendees

Revision ID: 0781b4df95e7
Revises: 61dff739f65b
Create Date: 2026-08-24 16:05:03.140108

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0781b4df95e7'
down_revision: Union[str, Sequence[str], None] = '61dff739f65b'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    # batch mode (a copy-and-move strategy) rather than plain
    # ALTER TABLE - SQLite can't ALTER a constraint in place,
    # only Postgres can. Using batch mode unconditionally keeps
    # this migration working on both dialects instead of having
    # two divergent versions.
    with op.batch_alter_table('unmatched_attendees') as batch_op:

        batch_op.add_column(
            sa.Column('suggested_participant_id', sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column('suggested_confidence', sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                'updated_at', sa.DateTime(timezone=True), nullable=False,
                server_default=sa.func.now()
            )
        )
        batch_op.create_index(
            op.f('ix_unmatched_attendees_suggested_participant_id'),
            ['suggested_participant_id'], unique=False
        )
        batch_op.create_unique_constraint(
            'uq_unmatched_cycle_technology_email',
            ['reporting_cycle_id', 'technology_id', 'raw_email']
        )
        batch_op.create_foreign_key(
            'fk_unmatched_attendees_suggested_participant_id',
            'participants', ['suggested_participant_id'], ['id']
        )


def downgrade() -> None:
    """Downgrade schema."""

    with op.batch_alter_table('unmatched_attendees') as batch_op:

        batch_op.drop_constraint(
            'fk_unmatched_attendees_suggested_participant_id',
            type_='foreignkey'
        )
        batch_op.drop_constraint(
            'uq_unmatched_cycle_technology_email', type_='unique'
        )
        batch_op.drop_index(
            op.f('ix_unmatched_attendees_suggested_participant_id')
        )
        batch_op.drop_column('updated_at')
        batch_op.drop_column('suggested_confidence')
        batch_op.drop_column('suggested_participant_id')
