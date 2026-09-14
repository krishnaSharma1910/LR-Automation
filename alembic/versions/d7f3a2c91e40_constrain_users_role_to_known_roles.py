"""constrain users.role to known roles

Adds a CHECK constraint so users.role can only hold a role that
lr/core/roles.py grants something to. Until now any string was
storable, and roles_for() defaulted every string that wasn't
"super_admin" to admin - so an unhandled role silently became a
full admin. The code now makes unknown roles fail closed; this
makes them unstorable in the first place. Defence in depth: the
constraint still holds if a future code path forgets a role.

The role list is written out literally, not imported from
lr/core/roles.py, on purpose: a migration must mean the same
thing forever, and would silently change if it read a live
constant. tests/test_roles.py checks the live database
constraint against the code's list instead.

Revision ID: d7f3a2c91e40
Revises: c4a91b7e2d38
Create Date: 2026-09-14

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'd7f3a2c91e40'
down_revision: Union[str, Sequence[str], None] = 'c4a91b7e2d38'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONSTRAINT_NAME = "ck_users_role"


def upgrade() -> None:
    """Upgrade schema."""
    # batch_alter_table so this also runs on SQLite, which can't
    # ADD CONSTRAINT in place. On Postgres it's a plain ALTER TABLE.
    with op.batch_alter_table("users") as batch_op:
        batch_op.create_check_constraint(
            CONSTRAINT_NAME, "role IN ('super_admin', 'admin', 'service')"
        )


def downgrade() -> None:
    """Downgrade schema."""
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint(CONSTRAINT_NAME, type_="check")
