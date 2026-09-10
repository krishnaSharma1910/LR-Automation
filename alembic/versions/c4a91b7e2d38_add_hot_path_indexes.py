"""add hot path indexes

Indexes for the columns the app filters and sorts on constantly but
which only ever had an index by accident of being a foreign key (or
not at all). Each one below is backed by a specific query that runs
on a page people open all day:

  participants.name                     ORDER BY company, name on
                                        every participant listing
  attendance_records.status             the Attendance page filter
  unmatched_attendees.review_status     the reconciliation queue's
  unmatched_attendees.classification    two standing filters, also
                                        counted on the dashboard
  batch_runs.started_at                 ORDER BY started_at DESC,
                                        dashboard "recent runs"
  reporting_cycle_participants.
    company_id                          snapshot lookups by company

Deliberately NOT indexed: reporting_cycles(year, month). It is
ordered by on every listing, but the table holds one row per
cohort/phase/month/year - a few dozen at most - and a sequential
scan plus sort beats an index scan at that size. An index there
would be cost with no benefit.

Revision ID: c4a91b7e2d38
Revises: e097abfc69d1
Create Date: 2026-09-10

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'c4a91b7e2d38'
down_revision: Union[str, Sequence[str], None] = 'e097abfc69d1'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_index(
        op.f('ix_participants_name'), 'participants', ['name'], unique=False
    )
    op.create_index(
        op.f('ix_attendance_records_status'),
        'attendance_records',
        ['status'],
        unique=False,
    )
    op.create_index(
        op.f('ix_unmatched_attendees_review_status'),
        'unmatched_attendees',
        ['review_status'],
        unique=False,
    )
    op.create_index(
        op.f('ix_unmatched_attendees_classification'),
        'unmatched_attendees',
        ['classification'],
        unique=False,
    )
    op.create_index(
        op.f('ix_batch_runs_started_at'),
        'batch_runs',
        ['started_at'],
        unique=False,
    )
    op.create_index(
        op.f('ix_reporting_cycle_participants_company_id'),
        'reporting_cycle_participants',
        ['company_id'],
        unique=False,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        op.f('ix_reporting_cycle_participants_company_id'),
        table_name='reporting_cycle_participants',
    )
    op.drop_index(op.f('ix_batch_runs_started_at'), table_name='batch_runs')
    op.drop_index(
        op.f('ix_unmatched_attendees_classification'),
        table_name='unmatched_attendees',
    )
    op.drop_index(
        op.f('ix_unmatched_attendees_review_status'),
        table_name='unmatched_attendees',
    )
    op.drop_index(
        op.f('ix_attendance_records_status'), table_name='attendance_records'
    )
    op.drop_index(op.f('ix_participants_name'), table_name='participants')
