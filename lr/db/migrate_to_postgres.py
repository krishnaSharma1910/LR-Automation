"""
=========================================================
Learning Report Automation

Module:
    migrate_to_postgres.py

Purpose:
    One-time data transfer from the local SQLite database into
    PostgreSQL, once Alembic has already created the schema
    there (`DATABASE_URL=<postgres-url> python -m alembic
    upgrade head`).

    Uses Base.metadata.sorted_tables (SQLAlchemy's own FK-
    dependency ordering) rather than a hand-maintained table
    list, and reuses the same Column type definitions for both
    the read (SQLite) and write (Postgres) side - booleans,
    datetimes, etc. get the correct per-dialect conversion for
    free because it's the same typed Table object either way,
    just bound to a different engine.

    IDs are preserved exactly (explicit INSERT with the
    original primary key), so foreign keys stay valid without
    remapping. Each table's identity sequence is reset
    afterward to MAX(id)+1, so the live application's own future
    inserts don't collide with the migrated rows.

Usage:
    DATABASE_URL=postgresql://user:pass@host:port/db \\
        python -m lr.db.migrate_to_postgres

Version:
    v1.0.0

Author:
    Krishna Sharma
=========================================================
"""

import os

from sqlalchemy import create_engine, select, text

from lr.core.logger import Logger
from lr.db.base import Base
from lr.db.session import DEFAULT_SQLITE_URL

# Import every model module so its table is registered on
# Base.metadata before sorted_tables is read.
from lr.db import models  # noqa: F401


def migrate():

    postgres_url = os.environ.get("DATABASE_URL")

    if not postgres_url or postgres_url.startswith("sqlite"):
        raise RuntimeError(
            "DATABASE_URL must be set to a PostgreSQL connection string "
            "before running this migration (it currently points at "
            "SQLite or is unset)."
        )

    sqlite_engine = create_engine(DEFAULT_SQLITE_URL)
    postgres_engine = create_engine(postgres_url)

    Logger.info(f"Source (SQLite):    {DEFAULT_SQLITE_URL}")
    Logger.info(f"Target (PostgreSQL): {postgres_url.split('@')[-1]}")

    with sqlite_engine.connect() as source_conn:

        for table in Base.metadata.sorted_tables:

            rows = [
                dict(row)
                for row in source_conn.execute(
                    select(table)
                ).mappings().all()
            ]

            with postgres_engine.begin() as target_conn:

                existing = target_conn.execute(
                    select(table)
                ).mappings().first()

                if existing is not None:
                    Logger.warning(
                        f"{table.name}: target already has data - "
                        f"skipping (not overwriting)"
                    )
                    continue

                if rows:
                    target_conn.execute(table.insert(), rows)

                if "id" in table.columns:

                    target_conn.execute(
                        text(
                            f"SELECT setval("
                            f"pg_get_serial_sequence('{table.name}', 'id'), "
                            f"COALESCE((SELECT MAX(id) FROM {table.name}), 1), "
                            f"(SELECT MAX(id) IS NOT NULL FROM {table.name})"
                            f")"
                        )
                    )

            Logger.success(f"{table.name}: {len(rows)} row(s) migrated")


if __name__ == "__main__":
    migrate()
