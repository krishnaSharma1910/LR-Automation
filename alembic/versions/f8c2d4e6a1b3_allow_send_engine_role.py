"""allow the send_engine role in users.role

Widens ck_users_role (added in d7f3a2c91e40) to admit the
Campaign Send Engine's dedicated role. Kept as its own revision,
landing with the send-engine endpoints that are the only thing the
role reaches, as the contract's build order asked.

The role list is written out literally for the same reason as in
d7f3a2c91e40; tests/test_roles.py checks it against lr/core/roles.py.

Revision ID: f8c2d4e6a1b3
Revises: e5b1c7d90a24
Create Date: 2026-09-15

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'f8c2d4e6a1b3'
down_revision: Union[str, Sequence[str], None] = 'e5b1c7d90a24'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CONSTRAINT_NAME = "ck_users_role"


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint(CONSTRAINT_NAME, type_="check")
        batch_op.create_check_constraint(
            CONSTRAINT_NAME,
            "role IN ('super_admin', 'admin', 'service', 'send_engine')",
        )


def downgrade() -> None:
    """Downgrade schema.

    Fails, correctly, while any send_engine account still exists -
    remove or re-role it first rather than have the constraint lie.
    """
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_constraint(CONSTRAINT_NAME, type_="check")
        batch_op.create_check_constraint(
            CONSTRAINT_NAME, "role IN ('super_admin', 'admin', 'service')"
        )
