"""add session_date to attendance_records and unmatched_attendees

Revision ID: c7e2d9a4f1b3
Revises: a3c9e1f7b2d4
Create Date: 2026-11-30

A technology can run more than once in a month (November 2026: Cyber
Security on the 12th and the 27th). Each session gets its own records,
told apart by the day it ran.

Additive, single deploy (DEPLOYMENT.md step 5): a new nullable column,
and each unique constraint swapped for one that also includes it.
The new constraints are strictly wider than the old ones - every row
the old constraint allowed is still allowed - and NULLS NOT DISTINCT
keeps a null session_date (LMS, and every existing row) to one row per
participant/technology/cycle, exactly as before. Old code still
running during the deploy only ever writes null-session rows, which
the new constraints treat the same way the old ones did.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'c7e2d9a4f1b3'
down_revision: Union[str, Sequence[str], None] = 'a3c9e1f7b2d4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    # batch_alter_table: plain ALTER TABLE on Postgres, a copy-and-move
    # rebuild on SQLite (the test sandbox), which can't drop a
    # constraint in place - same as 074bc2ce8069.
    with op.batch_alter_table('attendance_records') as batch_op:
        batch_op.add_column(sa.Column('session_date', sa.Date(), nullable=True))
        batch_op.drop_constraint(
            'uq_attendance_participant_technology_cycle', type_='unique'
        )
        batch_op.create_unique_constraint(
            'uq_attendance_participant_technology_cycle_session',
            ['participant_id', 'technology_id', 'reporting_cycle_id', 'session_date'],
            postgresql_nulls_not_distinct=True,
        )

    with op.batch_alter_table('unmatched_attendees') as batch_op:
        batch_op.add_column(sa.Column('session_date', sa.Date(), nullable=True))
        batch_op.drop_constraint('uq_unmatched_cycle_technology_email', type_='unique')
        batch_op.create_unique_constraint(
            'uq_unmatched_cycle_technology_session_email',
            ['reporting_cycle_id', 'technology_id', 'session_date', 'raw_email'],
            postgresql_nulls_not_distinct=True,
        )


def downgrade() -> None:

    # Fails if any participant/technology/cycle now has more than one
    # session - the old constraint can't hold those rows. Merge or
    # remove the extra sessions first.
    with op.batch_alter_table('unmatched_attendees') as batch_op:
        batch_op.drop_constraint(
            'uq_unmatched_cycle_technology_session_email', type_='unique'
        )
        batch_op.create_unique_constraint(
            'uq_unmatched_cycle_technology_email',
            ['reporting_cycle_id', 'technology_id', 'raw_email'],
        )
        batch_op.drop_column('session_date')

    with op.batch_alter_table('attendance_records') as batch_op:
        batch_op.drop_constraint(
            'uq_attendance_participant_technology_cycle_session', type_='unique'
        )
        batch_op.create_unique_constraint(
            'uq_attendance_participant_technology_cycle',
            ['participant_id', 'technology_id', 'reporting_cycle_id'],
        )
        batch_op.drop_column('session_date')
