"""add review_status/reviewed_by to unmatched_attendees

Revision ID: b2d5f8a1c3e7
Revises: a1c2e4f6b8d0
Create Date: 2026-08-25 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b2d5f8a1c3e7'
down_revision: Union[str, Sequence[str], None] = 'a1c2e4f6b8d0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


unmatched_attendees = sa.table(
    'unmatched_attendees',
    sa.column('review_status', sa.String),
    sa.column('resolved_participant_id', sa.Integer),
)


def upgrade() -> None:
    """Upgrade schema."""

    with op.batch_alter_table('unmatched_attendees') as batch_op:

        batch_op.add_column(
            sa.Column(
                'review_status', sa.String(length=20), nullable=False,
                server_default='pending'
            )
        )
        batch_op.add_column(
            sa.Column('reviewed_by', sa.String(length=255), nullable=True)
        )

    # Backfill: rows already approved (via approve_mapping) before
    # review_status existed must not silently revert to "pending".
    op.execute(
        unmatched_attendees.update()
        .where(unmatched_attendees.c.resolved_participant_id.isnot(None))
        .values(review_status='approved')
    )


def downgrade() -> None:
    """Downgrade schema."""

    with op.batch_alter_table('unmatched_attendees') as batch_op:

        batch_op.drop_column('reviewed_by')
        batch_op.drop_column('review_status')
