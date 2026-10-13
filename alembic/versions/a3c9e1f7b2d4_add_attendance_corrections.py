"""add attendance_corrections table

Revision ID: a3c9e1f7b2d4
Revises: 6b9f074bc0c6
Create Date: 2026-10-12

Append-only log of hand corrections to attendance_records (see
lr/db/attendance_corrections.py).
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'a3c9e1f7b2d4'
down_revision: Union[str, Sequence[str], None] = '6b9f074bc0c6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    op.create_table(
        'attendance_corrections',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('attendance_record_id', sa.Integer(), nullable=False),
        sa.Column('participant_id', sa.Integer(), nullable=False),
        sa.Column('technology_id', sa.Integer(), nullable=False),
        sa.Column('reporting_cycle_id', sa.Integer(), nullable=False),
        sa.Column('old_raw_minutes', sa.Integer(), nullable=True),
        sa.Column('old_status', sa.String(length=20), nullable=True),
        sa.Column('new_raw_minutes', sa.Integer(), nullable=False),
        sa.Column('new_status', sa.String(length=20), nullable=False),
        sa.Column('reason', sa.String(length=1000), nullable=False),
        sa.Column('corrected_by', sa.String(length=255), nullable=False),
        sa.Column('source', sa.String(length=500), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['attendance_record_id'], ['attendance_records.id']),
        sa.ForeignKeyConstraint(['participant_id'], ['participants.id']),
        sa.ForeignKeyConstraint(['technology_id'], ['technologies.id']),
        sa.ForeignKeyConstraint(['reporting_cycle_id'], ['reporting_cycles.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        op.f('ix_attendance_corrections_attendance_record_id'),
        'attendance_corrections', ['attendance_record_id'], unique=False,
    )
    op.create_index(
        op.f('ix_attendance_corrections_reporting_cycle_id'),
        'attendance_corrections', ['reporting_cycle_id'], unique=False,
    )


def downgrade() -> None:

    op.drop_index(
        op.f('ix_attendance_corrections_reporting_cycle_id'),
        table_name='attendance_corrections',
    )
    op.drop_index(
        op.f('ix_attendance_corrections_attendance_record_id'),
        table_name='attendance_corrections',
    )
    op.drop_table('attendance_corrections')
