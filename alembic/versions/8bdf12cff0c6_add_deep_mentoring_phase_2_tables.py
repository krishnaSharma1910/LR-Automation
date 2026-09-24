"""add deep mentoring phase 2 tables

Revision ID: 8bdf12cff0c6
Revises: dbd49096fa92
Create Date: 2026-09-23

Deep Mentoring Phase 2 (see DEEP_MENTORING.md, ROADMAP.md) adds the
persisted-attendance path alongside the existing read-only, stateless
Phase 1 CLI (lr/deep_mentoring/cli.py), which keeps working unchanged.
None of this touches attendance_records, reporting_cycles,
unmatched_attendees or roster snapshots - those stay the Zoom/WWRT
monthly pipeline's alone; Deep Mentoring data never mixes into the
monthly tally or vice versa.

- scheduled_sessions gains group_id/sequence_number (both nullable,
  unused by every existing send-engine code path) so a Deep Mentoring
  session can live in the table Graph meeting creation already
  targets, instead of a parallel table. A Deep Mentoring row always
  has external_system/external_ref NULL, so it can never collide with
  the send engine's upsert-by-external-ref (contract D17). A partial
  unique index keeps one group from holding two rows for the same
  session number, without constraining every other row in the table.
- deep_mentoring_attendance: one row per (scheduled_session,
  participant) actually seen in a Zoom/Teams export. No
  group_member_id and no versioned membership - each row snapshots
  how the person was identified AT CAPTURE TIME (roster_email,
  roster_name, link_method, link_score, source file, minutes). A
  later roster-link correction changes only rows captured after it;
  history here is never silently reattributed.
- deep_mentoring_review_queue: roster-link questions (kind=
  'roster_link', raised at import time, scheduled_session_id NULL)
  and Zoom-attendee questions (kind='zoom_attendee', raised at upload
  time) share one table, deliberately separate from
  unmatched_attendees - that table's shape (required
  reporting_cycle_id/technology_id/raw_email, and a unique constraint
  built around the monthly cycle) doesn't fit either kind of Deep
  Mentoring question without loosening it for a second, structurally
  different use case.

groups/group_members are NOT touched by this migration - their shape
(group_members' composite (group_id, participant_id) primary key, no
surrogate id) is relied on by the send engine as-is.

Option-set integers and status values are written out literally, not
imported from lr/core/option_sets.py or lr/db/models.py, so this
migration means the same thing forever - same convention as
e5b1c7d90a24.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = '8bdf12cff0c6'
down_revision: Union[str, Sequence[str], None] = 'dbd49096fa92'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    with op.batch_alter_table("scheduled_sessions") as batch_op:
        batch_op.add_column(sa.Column("group_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("sequence_number", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            "fk_scheduled_sessions_group_id_groups",
            "groups", ["group_id"], ["id"],
        )

    op.create_index(
        "uq_scheduled_sessions_group_sequence",
        "scheduled_sessions",
        ["group_id", "sequence_number"],
        unique=True,
        postgresql_where=sa.text("group_id IS NOT NULL"),
        sqlite_where=sa.text("group_id IS NOT NULL"),
    )

    op.create_table(
        "deep_mentoring_attendance",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("scheduled_session_id", sa.Integer(), nullable=False),
        sa.Column("participant_id", sa.Integer(), nullable=False),
        sa.Column("roster_email", sa.String(255), nullable=False),
        sa.Column("roster_name", sa.String(255), nullable=False),
        sa.Column("link_method", sa.String(30), nullable=False),
        sa.Column("link_score", sa.Float(), nullable=True),
        sa.Column("source", sa.String(255), nullable=False),
        sa.Column("minutes", sa.Integer(), nullable=False),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["scheduled_session_id"], ["scheduled_sessions.id"],
            name="fk_deep_mentoring_attendance_scheduled_session_id",
        ),
        sa.ForeignKeyConstraint(
            ["participant_id"], ["participants.id"],
            name="fk_deep_mentoring_attendance_participant_id",
        ),
        sa.UniqueConstraint(
            "scheduled_session_id", "participant_id",
            name="uq_deep_mentoring_attendance_session_participant",
        ),
        sa.CheckConstraint(
            "link_method IN ('exact_email', 'manual_override', "
            "'name_plus_company', 'name_plus_username')",
            name="ck_deep_mentoring_attendance_link_method",
        ),
    )
    op.create_index(
        "ix_deep_mentoring_attendance_participant_id",
        "deep_mentoring_attendance", ["participant_id"],
    )

    op.create_table(
        "deep_mentoring_review_queue",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("scheduled_session_id", sa.Integer(), nullable=True),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("raw_name", sa.String(255), nullable=False),
        sa.Column("raw_email", sa.String(255), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("candidates", sa.JSON(), nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("resolved_by", sa.String(255), nullable=True),
        sa.Column("resolution", sa.String(500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["group_id"], ["groups.id"],
            name="fk_deep_mentoring_review_queue_group_id",
        ),
        sa.ForeignKeyConstraint(
            ["scheduled_session_id"], ["scheduled_sessions.id"],
            name="fk_deep_mentoring_review_queue_scheduled_session_id",
        ),
        sa.CheckConstraint(
            "kind IN ('roster_link', 'zoom_attendee')",
            name="ck_deep_mentoring_review_queue_kind",
        ),
        sa.CheckConstraint(
            "(resolved_at IS NULL) = (resolved_by IS NULL)",
            name="ck_deep_mentoring_review_queue_resolution_pair",
        ),
    )
    op.create_index(
        "ix_deep_mentoring_review_queue_group_id",
        "deep_mentoring_review_queue", ["group_id"],
    )


def downgrade() -> None:

    op.drop_index(
        "ix_deep_mentoring_review_queue_group_id",
        table_name="deep_mentoring_review_queue",
    )
    op.drop_table("deep_mentoring_review_queue")

    op.drop_index(
        "ix_deep_mentoring_attendance_participant_id",
        table_name="deep_mentoring_attendance",
    )
    op.drop_table("deep_mentoring_attendance")

    op.drop_index(
        "uq_scheduled_sessions_group_sequence",
        table_name="scheduled_sessions",
    )
    with op.batch_alter_table("scheduled_sessions") as batch_op:
        batch_op.drop_constraint(
            "fk_scheduled_sessions_group_id_groups", type_="foreignkey"
        )
        batch_op.drop_column("sequence_number")
        batch_op.drop_column("group_id")
