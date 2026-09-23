"""add deep_mentoring_roster_links

Revision ID: bf51a19fa6e8
Revises: d7446aa0a5a6
Create Date: 2026-09-23

Closes a real gap: the attendance-upload endpoint was reading the
roster workbook and roster_overrides.csv off local disk at request
time - files that exist on Krishna's machine, not on a deployed
server. group_members already carries the membership; the only thing
missing was each member's ROSTER-SIDE identity (roster_email/
roster_name, and how it was linked) - the roster is self-reported
form data and sometimes differs from the participant's real Postgres
identity (see roster_linker.py's module docstring), so matching still
needs both identities, not just the participant's own.

deep_mentoring_roster_links holds that, one row per (group_id,
participant_id) - the same pair group_members already keys on, and a
composite FK back to it, so a roster link can never exist for a
non-membership. Written and updated only by
lr/deep_mentoring/db_import.py's deliberate, out-of-band import -
never read from a file, never recomputed inside a web request; see
attendance_import.py's docstring for why.
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'bf51a19fa6e8'
down_revision: Union[str, Sequence[str], None] = 'd7446aa0a5a6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:

    op.create_table(
        "deep_mentoring_roster_links",
        sa.Column("group_id", sa.Integer(), primary_key=True),
        sa.Column("participant_id", sa.Integer(), primary_key=True),
        sa.Column("roster_email", sa.String(255), nullable=False),
        sa.Column("roster_name", sa.String(255), nullable=False),
        sa.Column("link_method", sa.String(30), nullable=False),
        sa.Column("link_score", sa.Float(), nullable=True),
        sa.Column("imported_by", sa.String(255), nullable=False),
        sa.Column("imported_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["group_id", "participant_id"],
            ["group_members.group_id", "group_members.participant_id"],
            name="fk_deep_mentoring_roster_links_group_member",
        ),
        sa.CheckConstraint(
            "link_method IN ('exact_email', 'manual_override', "
            "'name_plus_company', 'name_plus_username')",
            name="ck_deep_mentoring_roster_links_link_method",
        ),
    )
    op.create_index(
        "ix_deep_mentoring_roster_links_participant_id",
        "deep_mentoring_roster_links", ["participant_id"],
    )


def downgrade() -> None:

    op.drop_index(
        "ix_deep_mentoring_roster_links_participant_id",
        table_name="deep_mentoring_roster_links",
    )
    op.drop_table("deep_mentoring_roster_links")
