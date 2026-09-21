"""add roster_order to participants

The roster-snapshot pipeline had no ORDER BY anywhere in the chain that
builds a company's roster rows (lr/db/roster_snapshot.py), so worksheet
row order was whatever Postgres felt like returning - stable-looking by
accident, not by rule. September 2026 was the first cycle to actually go
through that pipeline (June/July/August were grandfathered, generated
the old way straight off a hand-arranged template) and its row order
came out different from August's with no code change, which is exactly
the bug this column exists to close.

Nullable: every existing row predates this column. Populated once from
August 2026's workbook - the last report generated the old way, so its
per-company row order is the one everyone's used to reading - by
lr/db/backfill_roster_order.py, run once after this migration. Anyone
not on that roster (new hires added since) stays NULL and sorts after
everyone who has a value.

Revision ID: dbd49096fa92
Revises: 8d2b85111045
Create Date: 2026-09-21

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'dbd49096fa92'
down_revision: Union[str, Sequence[str], None] = '8d2b85111045'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("participants") as batch_op:
        batch_op.add_column(sa.Column('roster_order', sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("participants") as batch_op:
        batch_op.drop_column('roster_order')
