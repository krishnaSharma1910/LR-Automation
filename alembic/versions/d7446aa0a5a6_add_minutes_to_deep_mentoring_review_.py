"""add minutes to deep_mentoring_review_queue

Revision ID: d7446aa0a5a6
Revises: 8bdf12cff0c6
Create Date: 2026-09-23

Phase 2 step (b): a zoom_attendee review row needs the attendee's
observed minutes, same as the Phase 1 workbook's Review sheet shows -
useful context for whoever resolves "who is this" (a five-minute
straggler and a fifty-minute regular attendee aren't equally urgent).
Missed in step (a)'s original deep_mentoring_review_queue shape;
added now, before this table holds anything but throwaway-branch
data.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd7446aa0a5a6'
down_revision: Union[str, Sequence[str], None] = '8bdf12cff0c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    with op.batch_alter_table("deep_mentoring_review_queue") as batch_op:
        batch_op.add_column(sa.Column("minutes", sa.Integer(), nullable=True))


def downgrade() -> None:

    with op.batch_alter_table("deep_mentoring_review_queue") as batch_op:
        batch_op.drop_column("minutes")
