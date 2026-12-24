import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import create_async_engine

from alembic import context
from pulserisk.config import get_database_ssl_config, get_database_url
from pulserisk.storage import models  # noqa: F401
from pulserisk.storage.base import Base

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)


# Register all SQLAlchemy models for migration discovery.
target_metadata = Base.metadata


def run_migrations_offline() -> None:
    """Generate SQL migrations without opening a database connection."""

    url = get_database_url().render_as_string(hide_password=False)

    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


def include_name(name, type_, parent_names):
    # AsyncPostgresSaver owns these tables. Autogeneration must never drop them.
    return type_ != "table" or name not in {
        "checkpoints", "checkpoint_blobs", "checkpoint_writes", "checkpoint_migrations"
    }


def do_run_migrations(connection: Connection) -> None:
    """Run migrations using a synchronous SQLAlchemy connection."""

    context.configure(
        connection=connection,
        include_name=include_name,
        target_metadata=target_metadata,
        compare_type=True,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Create an async engine and execute Alembic migrations."""

    engine_options = {"poolclass": pool.NullPool}
    ssl_config = get_database_ssl_config()
    if ssl_config is not None:
        engine_options["connect_args"] = {"ssl": ssl_config}

    engine = create_async_engine(get_database_url(), **engine_options)

    try:
        async with engine.connect() as connection:
            await connection.run_sync(do_run_migrations)
    finally:
        await engine.dispose()


def run_migrations_online() -> None:
    """Run migrations with a live database connection."""

    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
