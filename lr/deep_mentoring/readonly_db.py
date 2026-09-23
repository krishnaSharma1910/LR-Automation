"""
=========================================================
Learning Report Automation

Module:
    lr/deep_mentoring/readonly_db.py

Purpose:
    Builds a Postgres connection that refuses writes at the
    database itself, not just by convention. Deep Mentoring
    Phase 1 reads participants/companies from production and
    must never write to it - default_transaction_read_only=on
    makes every transaction opened on this connection reject
    INSERT/UPDATE/DELETE/DDL with a server-side error
    (psycopg2.errors.ReadOnlySqlTransaction), so a bug in this
    pipeline can't silently mutate production data. See
    tests/test_deep_mentoring_readonly_db.py for a real write
    attempt through this connection failing.

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine


def build_readonly_engine(database_url: str) -> Engine:

    if not database_url.startswith("postgresql"):

        raise ValueError(
            "Deep Mentoring's read-only connection only supports "
            "Postgres (production) - default_transaction_read_only "
            "is a Postgres session option with no SQLite "
            f"equivalent. Got: {database_url.split('://', 1)[0]}"
        )

    return create_engine(
        database_url,
        connect_args={"options": "-c default_transaction_read_only=on"},
        pool_pre_ping=True,
    )
