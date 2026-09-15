"""relax scheduled_sessions for the session/delivery split

Contract D22/D23. session_type, starts_at and ends_at become
nullable:

  D22 - session_type is never supplied by either send-engine
        endpoint now. Dataverse's Campaign trigger omits
        new_sessiontype entirely when it is null (OData drops null
        fields), and nothing downstream reads this column, so no
        fetch is added for it. The column and its CHECK stay as the
        documented target shape for the (deferred) Group Type <->
        SessionType rule.

  D23 - POST /send-engine/deliveries no longer carries session
        details (subject, webinar_title, start/end, delivery_method)
        at all - those move to a new POST /send-engine/sessions.
        /deliveries keeps a find-or-create fallback for a session
        POST that was missed, but that fallback now has nothing to
        put in starts_at/ends_at, so they must accept null until a
        real /sessions call fills them in.

No existing row is affected: nothing has written to
scheduled_sessions in any environment yet (verified before writing
this migration).

The three CHECK constraints on these columns need no change -
Postgres CHECK passes automatically when the checked column is NULL.

Revision ID: a3c6e9f2b7d5
Revises: f8c2d4e6a1b3
Create Date: 2026-09-16

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'a3c6e9f2b7d5'
down_revision: Union[str, Sequence[str], None] = 'f8c2d4e6a1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    with op.batch_alter_table("scheduled_sessions") as batch_op:
        batch_op.alter_column("session_type", nullable=True)
        batch_op.alter_column("starts_at", nullable=True)
        batch_op.alter_column("ends_at", nullable=True)


def downgrade() -> None:
    """Downgrade schema.

    Fails, correctly, if any row created under the relaxed schema
    (a D23 fallback stub, or any session missing session_type) still
    has a null in one of these columns - backfill or delete those
    rows first rather than have the constraint silently start
    rejecting nothing.
    """
    with op.batch_alter_table("scheduled_sessions") as batch_op:
        batch_op.alter_column("session_type", nullable=False)
        batch_op.alter_column("starts_at", nullable=False)
        batch_op.alter_column("ends_at", nullable=False)
