"""teams attendance wiring: session report links, trainers, email-less guests

Revision ID: d4f8b2a6c9e1
Revises: c7e2d9a4f1b3
Create Date: 2026-12-15

Teams attendance goes into the review queue and the monthly report
(lr/api/services/teams_attendance_service.py):

- scheduled_sessions gets technology_id, cohort and phase (which
  monthly report its attendance belongs to - month and year come from
  starts_at) and meeting_format (lecture / doubt_clearing).
- trainers + scheduled_session_trainers: who delivers each session.
  Trainers are left out of attendance and, later, made the meeting's
  only presenters.
- unmatched_attendees.raw_email becomes nullable, with raw_identity_id
  for a Teams guest who joined with no email. The unique constraint
  gains raw_identity_id; raw_identity_id is null on every existing row,
  so with NULLS NOT DISTINCT every row the old constraint allowed is
  still allowed and nothing else is newly allowed for rows with an
  email.

Additive, single deploy (DEPLOYMENT.md step 5): new nullable columns,
new tables, a NOT NULL relaxed and a unique constraint widened. Code
still running during the deploy never writes a null email, so the
wider constraint and the new CHECK change nothing for it.

Downgrade fails while any email-less guest row exists (raw_email can't
be made NOT NULL again over them) - remove or resolve those first.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'd4f8b2a6c9e1'
down_revision: Union[str, Sequence[str], None] = 'c7e2d9a4f1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    # batch_alter_table: plain ALTER TABLE on Postgres, a copy-and-move
    # rebuild on SQLite (the test sandbox) - same as c7e2d9a4f1b3.
    with op.batch_alter_table('scheduled_sessions') as batch_op:
        batch_op.add_column(sa.Column('technology_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('cohort', sa.String(50), nullable=True))
        batch_op.add_column(sa.Column('phase', sa.String(50), nullable=True))
        batch_op.add_column(sa.Column('meeting_format', sa.String(20), nullable=True))
        batch_op.create_foreign_key(
            'fk_scheduled_sessions_technology_id_technologies',
            'technologies', ['technology_id'], ['id'],
        )
        batch_op.create_index(
            'ix_scheduled_sessions_technology_id', ['technology_id']
        )
        batch_op.create_check_constraint(
            'ck_scheduled_sessions_meeting_format',
            "meeting_format IN ('doubt_clearing', 'lecture')",
        )

    op.create_table(
        'trainers',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('email', sa.String(255), nullable=False),
        sa.Column(
            'is_internal', sa.Boolean(), nullable=False, server_default=sa.false()
        ),
        sa.Column('entra_object_id', sa.String(64), nullable=True),
        sa.Column('active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint('email', name='uq_trainers_email'),
    )

    op.create_table(
        'scheduled_session_trainers',
        sa.Column(
            'session_id', sa.Integer(),
            sa.ForeignKey('scheduled_sessions.id'), primary_key=True,
        ),
        sa.Column(
            'trainer_id', sa.Integer(),
            sa.ForeignKey('trainers.id'), primary_key=True,
        ),
    )
    op.create_index(
        'ix_scheduled_session_trainers_trainer_id',
        'scheduled_session_trainers', ['trainer_id'],
    )

    with op.batch_alter_table('unmatched_attendees') as batch_op:
        batch_op.add_column(sa.Column('raw_identity_id', sa.String(255), nullable=True))
        batch_op.alter_column(
            'raw_email', existing_type=sa.String(255), nullable=True
        )
        batch_op.drop_constraint(
            'uq_unmatched_cycle_technology_session_email', type_='unique'
        )
        batch_op.create_unique_constraint(
            'uq_unmatched_cycle_technology_session_attendee',
            ['reporting_cycle_id', 'technology_id', 'session_date',
             'raw_email', 'raw_identity_id'],
            postgresql_nulls_not_distinct=True,
        )
        batch_op.create_check_constraint(
            'ck_unmatched_attendees_email_or_identity',
            'raw_email IS NOT NULL OR raw_identity_id IS NOT NULL',
        )


def downgrade() -> None:

    with op.batch_alter_table('unmatched_attendees') as batch_op:
        batch_op.drop_constraint(
            'ck_unmatched_attendees_email_or_identity', type_='check'
        )
        batch_op.drop_constraint(
            'uq_unmatched_cycle_technology_session_attendee', type_='unique'
        )
        batch_op.create_unique_constraint(
            'uq_unmatched_cycle_technology_session_email',
            ['reporting_cycle_id', 'technology_id', 'session_date', 'raw_email'],
            postgresql_nulls_not_distinct=True,
        )
        batch_op.alter_column(
            'raw_email', existing_type=sa.String(255), nullable=False
        )
        batch_op.drop_column('raw_identity_id')

    op.drop_index(
        'ix_scheduled_session_trainers_trainer_id',
        table_name='scheduled_session_trainers',
    )
    op.drop_table('scheduled_session_trainers')
    op.drop_table('trainers')

    with op.batch_alter_table('scheduled_sessions') as batch_op:
        batch_op.drop_constraint('ck_scheduled_sessions_meeting_format', type_='check')
        batch_op.drop_index('ix_scheduled_sessions_technology_id')
        batch_op.drop_constraint(
            'fk_scheduled_sessions_technology_id_technologies', type_='foreignkey'
        )
        batch_op.drop_column('meeting_format')
        batch_op.drop_column('phase')
        batch_op.drop_column('cohort')
        batch_op.drop_column('technology_id')
