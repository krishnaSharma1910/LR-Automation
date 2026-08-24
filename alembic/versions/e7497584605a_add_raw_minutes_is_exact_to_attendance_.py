"""add raw_minutes_is_exact to attendance_records

Revision ID: e7497584605a
Revises: f2fd539b0688
Create Date: 2026-08-24 11:24:46.895374

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e7497584605a'
down_revision: Union[str, Sequence[str], None] = 'f2fd539b0688'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""

    # server_default=true so the ALTER TABLE succeeds against
    # existing rows (SQLite/Postgres both need a default to add
    # a NOT NULL column to a non-empty table).
    op.add_column(
        'attendance_records',
        sa.Column(
            'raw_minutes_is_exact', sa.Boolean(),
            nullable=False, server_default=sa.true()
        )
    )

    # Every row that already exists at this point was written
    # before the raw/capped split existed - its raw_minutes
    # actually holds the capped value, not a true raw total, and
    # that can't be recovered from the source workbook (the
    # original number was already overwritten by the cap when
    # the workbook was generated). Explicitly flag these rather
    # than defaulting them to "exact" alongside genuinely raw
    # records written after this migration.
    op.execute(
        "UPDATE attendance_records SET raw_minutes_is_exact = false"
    )

    # The server default is left in place rather than dropped -
    # SQLite can't drop a column default without a full table
    # rebuild (batch mode), and a harmless server-side default
    # doesn't affect correctness: the application always sets
    # this field explicitly (lr/db/write_path.py), the same as
    # every other field on this model.


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('attendance_records', 'raw_minutes_is_exact')
