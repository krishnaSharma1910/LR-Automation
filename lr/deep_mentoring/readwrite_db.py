"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/readwrite_db.py

Purpose:
    Deep Mentoring Phase 2's write-capable connection - same
    Postgres-only guard as readonly_db.py, but without
    default_transaction_read_only: db_import.py's whole point is
    to write groups/group_members/deep_mentoring_* rows.

    Deliberately a separate module from readonly_db.py, not a
    parameter on it, so Phase 1's cli.py (which imports
    build_readonly_engine, never this) can't be handed a
    write-capable connection by a careless refactor - the two
    call sites stay visibly different at a glance.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


def build_readwrite_engine(database_url: str) -> Engine:

    if not database_url.startswith("postgresql"):

        raise ValueError(
            "Deep Mentoring's write connection only supports "
            f"Postgres. Got: {database_url.split('://', 1)[0]}"
        )

    return create_engine(database_url, pool_pre_ping=True)
