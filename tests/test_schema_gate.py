"""
lr/db/schema_gate.py - production's deploy-time check. Pass/fail
follows check_schema_version() exactly (behind, never migrated and
unreachable fail; at head and ahead pass); the gate adds the exit code,
the printed target, and failing closed on a non-Postgres URL.

No real database needed: SQLite stands in for the alembic_version
table, and "unreachable" is a Postgres URL pointing at a closed port.
"""

import os
import subprocess
import sys

from sqlalchemy import create_engine, text

from config.settings import ROOT_DIR
from lr.db.schema_check import get_repo_head
from lr.db.schema_gate import gate, run

# Nothing listens on port 1, so the connection is refused at once.
UNREACHABLE_URL = "postgresql://nobody:nothing@127.0.0.1:1/neondb"

# This repo's first migration: always an ancestor of the head.
KNOWN_ANCESTOR_REVISION = "5de8d3b7784e"


def _engine_at(version_num):

    engine = create_engine("sqlite:///:memory:")

    if version_num is not None:
        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)"))
            connection.execute(text("INSERT INTO alembic_version VALUES (:v)"), {"v": version_num})

    return engine


def test_passes_at_head(capsys):
    assert gate(_engine_at(get_repo_head())) == 0
    assert "schema gate: PASS" in capsys.readouterr().out


def test_passes_when_the_database_is_ahead(capsys):
    # Migrate-then-push: production's database is migrated before the
    # commit carrying that migration file is deployed.
    assert gate(_engine_at("a_revision_this_commit_doesnt_have")) == 0
    assert "schema gate: PASS" in capsys.readouterr().out


def test_fails_when_the_database_is_behind(capsys):
    assert gate(_engine_at(KNOWN_ANCESTOR_REVISION)) == 1
    out = capsys.readouterr().out
    assert "schema gate: FAIL" in out and "BEHIND" in out


def test_fails_when_never_migrated(capsys):
    assert gate(_engine_at(None)) == 1
    assert "never migrated" in capsys.readouterr().out


def test_fails_when_unreachable_and_prints_its_target(capsys):
    assert run(UNREACHABLE_URL) == 1
    out = capsys.readouterr().out
    assert "schema gate target: 127.0.0.1/neondb" in out
    assert "unreachable" in out


def test_fails_closed_on_a_non_postgres_url(capsys):
    # What an unset DATABASE_URL turns into (lr/db/session.py's SQLite
    # fallback) - the startup check would skip it; the gate must not.
    assert run("sqlite:///data/db/lr_automation.db") == 1
    assert "not a Postgres URL" in capsys.readouterr().out


def test_module_entry_point_exits_non_zero_for_an_unreachable_database():
    # The exact command production's Build Command runs, with this
    # process's DATABASE_URL replaced - an environment variable always
    # wins over .env (lr/db/session.py).
    result = subprocess.run(
        [sys.executable, "-m", "lr.db.schema_gate"],
        cwd=ROOT_DIR,
        env={**os.environ, "DATABASE_URL": UNREACHABLE_URL, "PYTHONPATH": str(ROOT_DIR)},
        capture_output=True,
        text=True,
        timeout=120,
    )

    assert result.returncode == 1
    assert "schema gate target: 127.0.0.1/neondb" in result.stdout
