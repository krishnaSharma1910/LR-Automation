import sys
from logging.config import fileConfig
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy import pool
from sqlalchemy.engine import make_url

from alembic import context

# Repo root isn't on sys.path when Alembic runs standalone -
# needed so `import lr.db...` / `import config...` resolve.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lr.db.base import Base
from lr.db.session import DATABASE_URL

# Import every model module here so its tables register on
# Base.metadata before autogenerate reads it - a model class
# that's never imported is invisible to migrations.
from lr.db import models  # noqa: F401

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Reads the same DATABASE_URL the application itself uses
# (lr/db/session.py), so migrations always target whatever
# database the app is actually configured for - defaults to
# the local SQLite file, overridden by the DATABASE_URL env
# var (e.g. once a Postgres instance is set up).
#
# Deliberately NOT routed through config.set_main_option() /
# the alembic.ini file: ConfigParser treats "%" as the start of
# an interpolation sequence, and a URL-encoded password (e.g.
# "%40" for "@") makes it raise ValueError before a connection
# is ever attempted. run_migrations_online() below builds the
# engine directly from this variable instead.

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# add your model's MetaData object here
# for 'autogenerate' support
target_metadata = Base.metadata

# Stated, not inferred: "Running upgrade ... -> ..." on its own reads as
# environment-agnostic even though DATABASE_URL is whatever this process's
# environment happens to hold right now - the exact ambiguity that has
# already produced more than one silently-wrong "migration applied" claim
# (see DEPLOYMENT.md). No credentials in this line - make_url() gives the
# host/database without touching username/password.
_target = make_url(DATABASE_URL)
print(f"alembic target: {_target.host or '(local file)'}/{_target.database}")

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    context.configure(
        url=DATABASE_URL,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode.

    In this scenario we need to create an Engine
    and associate a connection with the context.

    """
    connectable = create_engine(DATABASE_URL, poolclass=pool.NullPool)

    with connectable.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata
        )

        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
