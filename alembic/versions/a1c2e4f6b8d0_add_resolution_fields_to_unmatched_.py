"""add resolution fields to unmatched_attendees

Revision ID: a1c2e4f6b8d0
Revises: f963bdc4b3eb
Create Date: 2026-08-24 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1c2e4f6b8d0'
down_revision: Union[str, Sequence[str], None] = 'f963bdc4b3eb'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    with op.batch_alter_table('unmatched_attendees') as batch_op:

        batch_op.add_column(
            sa.Column('resolved_participant_id', sa.Integer(), nullable=True)
        )
        batch_op.add_column(
            sa.Column(
                'resolved_at', sa.DateTime(timezone=True), nullable=True
            )
        )
        batch_op.create_index(
            op.f('ix_unmatched_attendees_resolved_participant_id'),
            ['resolved_participant_id'], unique=False
        )
        batch_op.create_foreign_key(
            'fk_unmatched_attendees_resolved_participant_id',
            'participants', ['resolved_participant_id'], ['id']
        )


def downgrade() -> None:
    """Downgrade schema."""

    with op.batch_alter_table('unmatched_attendees') as batch_op:

        batch_op.drop_constraint(
            'fk_unmatched_attendees_resolved_participant_id',
            type_='foreignkey'
        )
        batch_op.drop_index(
            op.f('ix_unmatched_attendees_resolved_participant_id')
        )
        batch_op.drop_column('resolved_at')
        batch_op.drop_column('resolved_participant_id')
