"""add groups, sessions, company email domains; rename zoom_email

One batch, per the contract's build order:

  E14 groups                    a targeting set, NOT an employer
  E15 group_members             many-to-many groups <-> participants
  E16 distribution_lists
  E17 distribution_list_groups  many-to-many lists <-> groups
  E1  scheduled_sessions        successor to the Dataverse Campaign
  E2  session_recipients        per-recipient delivery log
  E3  reconciliation_mappings.zoom_email -> source_email
  E12 company_email_domains     a domain resolves to at most one company

E4 (companies.type) is withdrawn and E5 deferred - neither is here.

external_system/external_ref are nullable and unique as a pair. A
CHECK keeps them set together, so a ref can never exist without the
system that gives it meaning. Postgres UNIQUE admits many NULLs, which
is what "unique where not null" needs.

No foreign key cascades (contract clause 15): nothing is deleted as a
side effect.

Option-set integers and status values are written out literally, not
imported from lr/core/option_sets.py, so this migration means the same
thing forever.

Option-set columns are INTEGER, not SMALLINT. The contract's D1 says
smallint for groups.type, but Dataverse option values start at
100000000 and SMALLINT holds at most 32767 - the first insert fails.

Revision ID: e5b1c7d90a24
Revises: d7f3a2c91e40
Create Date: 2026-09-15

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'e5b1c7d90a24'
down_revision: Union[str, Sequence[str], None] = 'd7f3a2c91e40'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _external_ref_columns() -> list:
    return [
        sa.Column('external_system', sa.String(length=50), nullable=True),
        sa.Column('external_ref', sa.String(length=255), nullable=True),
    ]


def _external_ref_constraints(table: str) -> list:
    return [
        sa.UniqueConstraint(
            'external_system', 'external_ref', name=f'uq_{table}_external_ref'
        ),
        sa.CheckConstraint(
            '(external_system IS NULL) = (external_ref IS NULL)',
            name=f'ck_{table}_external_ref_pair',
        ),
    ]


def upgrade() -> None:
    """Upgrade schema."""

    # E14
    op.create_table(
        'groups',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        sa.Column('type', sa.Integer(), nullable=False),
        *_external_ref_columns(),
        sa.Column('active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint(
            'type IN (100000000, 100000001, 100000002)', name='ck_groups_type'
        ),
        *_external_ref_constraints('groups'),
    )

    # E15. The composite primary key is the UNIQUE (group_id,
    # participant_id); participant_id gets its own index for the
    # reverse lookup, same as every other foreign key here.
    op.create_table(
        'group_members',
        sa.Column('group_id', sa.Integer(), nullable=False),
        sa.Column('participant_id', sa.Integer(), nullable=False),
        sa.Column('added_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('added_by', sa.String(length=255), nullable=False),
        sa.ForeignKeyConstraint(['group_id'], ['groups.id']),
        sa.ForeignKeyConstraint(['participant_id'], ['participants.id']),
        sa.PrimaryKeyConstraint('group_id', 'participant_id'),
    )
    op.create_index(
        'ix_group_members_participant_id', 'group_members', ['participant_id']
    )

    # E16
    op.create_table(
        'distribution_lists',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('name', sa.String(length=255), nullable=False),
        *_external_ref_columns(),
        sa.Column('active', sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.PrimaryKeyConstraint('id'),
        *_external_ref_constraints('distribution_lists'),
    )

    # E17
    op.create_table(
        'distribution_list_groups',
        sa.Column('distribution_list_id', sa.Integer(), nullable=False),
        sa.Column('group_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['distribution_list_id'], ['distribution_lists.id']),
        sa.ForeignKeyConstraint(['group_id'], ['groups.id']),
        sa.PrimaryKeyConstraint('distribution_list_id', 'group_id'),
    )
    op.create_index(
        'ix_distribution_list_groups_group_id', 'distribution_list_groups', ['group_id']
    )

    # E1
    op.create_table(
        'scheduled_sessions',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('subject', sa.String(length=500), nullable=True),
        sa.Column('webinar_title', sa.String(length=500), nullable=True),
        sa.Column('session_type', sa.Integer(), nullable=False),
        sa.Column('delivery_method', sa.Integer(), nullable=True),
        sa.Column('starts_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('ends_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            'timezone', sa.String(length=64), nullable=False,
            server_default='Asia/Kolkata',
        ),
        sa.Column(
            'lifecycle_status', sa.String(length=20), nullable=False,
            server_default='scheduled',
        ),
        *_external_ref_columns(),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.CheckConstraint(
            'session_type IN (100000000, 100000001, 100000002, 100000003)',
            name='ck_scheduled_sessions_session_type',
        ),
        sa.CheckConstraint(
            'delivery_method IN (100000000, 100000001)',
            name='ck_scheduled_sessions_delivery_method',
        ),
        sa.CheckConstraint(
            "lifecycle_status IN ('scheduled', 'cancelled', 'completed')",
            name='ck_scheduled_sessions_lifecycle_status',
        ),
        *_external_ref_constraints('scheduled_sessions'),
    )

    # E2. session_id is NOT NULL: a Campaign is always an invitation
    # to one session (Stream B, Q10). The unique pair leads with
    # session_id, so it also serves lookups by session.
    op.create_table(
        'session_recipients',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('session_id', sa.Integer(), nullable=False),
        sa.Column('participant_id', sa.Integer(), nullable=False),
        sa.Column('recipient_name', sa.String(length=255), nullable=True),
        sa.Column('recipient_email', sa.String(length=255), nullable=False),
        sa.Column('delivery_status', sa.String(length=20), nullable=False),
        sa.Column('error_detail', sa.String(length=2000), nullable=True),
        sa.Column('sent_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('attempt_count', sa.Integer(), nullable=False, server_default='1'),
        sa.Column('last_attempt_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(['session_id'], ['scheduled_sessions.id']),
        sa.ForeignKeyConstraint(['participant_id'], ['participants.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'session_id', 'participant_id', name='uq_session_recipient'
        ),
        sa.CheckConstraint(
            "delivery_status IN ('sent', 'failed')",
            name='ck_session_recipients_delivery_status',
        ),
    )
    op.create_index(
        'ix_session_recipients_participant_id', 'session_recipients', ['participant_id']
    )

    # E3. Index dropped and recreated around the rename because
    # batch mode on SQLite rebuilds the table.
    op.drop_index(
        'ix_reconciliation_mappings_zoom_email', table_name='reconciliation_mappings'
    )
    with op.batch_alter_table('reconciliation_mappings') as batch_op:
        batch_op.alter_column('zoom_email', new_column_name='source_email')
    op.create_index(
        'ix_reconciliation_mappings_source_email', 'reconciliation_mappings',
        ['source_email'], unique=True,
    )

    # E12. Lowercase is enforced so "Dell.com" can't sit beside
    # "dell.com" and defeat the uniqueness that is the point of the
    # table.
    op.create_table(
        'company_email_domains',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('company_id', sa.Integer(), nullable=False),
        sa.Column('domain', sa.String(length=255), nullable=False),
        sa.ForeignKeyConstraint(['company_id'], ['companies.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('domain', name='uq_company_email_domains_domain'),
        sa.CheckConstraint(
            'domain = lower(domain)', name='ck_company_email_domains_lowercase'
        ),
    )
    op.create_index(
        'ix_company_email_domains_company_id', 'company_email_domains', ['company_id']
    )


def downgrade() -> None:
    """Downgrade schema."""

    op.drop_index('ix_company_email_domains_company_id', table_name='company_email_domains')
    op.drop_table('company_email_domains')

    op.drop_index(
        'ix_reconciliation_mappings_source_email', table_name='reconciliation_mappings'
    )
    with op.batch_alter_table('reconciliation_mappings') as batch_op:
        batch_op.alter_column('source_email', new_column_name='zoom_email')
    op.create_index(
        'ix_reconciliation_mappings_zoom_email', 'reconciliation_mappings',
        ['zoom_email'], unique=True,
    )

    op.drop_index('ix_session_recipients_participant_id', table_name='session_recipients')
    op.drop_table('session_recipients')
    op.drop_table('scheduled_sessions')

    op.drop_index(
        'ix_distribution_list_groups_group_id', table_name='distribution_list_groups'
    )
    op.drop_table('distribution_list_groups')
    op.drop_table('distribution_lists')

    op.drop_index('ix_group_members_participant_id', table_name='group_members')
    op.drop_table('group_members')
    op.drop_table('groups')
