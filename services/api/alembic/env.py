"""Alembic environment bound exclusively to MigrationSettings and mmm_schema_owner."""

from logging.config import fileConfig

from sqlalchemy import create_engine, pool

from alembic import context
from app.core.migration_config import get_migration_settings
from app.core.migration_guard import (
    validate_migration_target_config,
    verify_and_assume_schema_owner,
)
from app.db import models as _models  # noqa: F401 - explicit model registration
from app.db.base import MMM_SCHEMA, Base

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    settings = get_migration_settings()
    url = settings.require_database_url()
    validate_migration_target_config(
        db_name=settings.db_name,
        db_port=settings.db_port,
        db_user=settings.db_user,
    )
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        include_schemas=True,
        version_table_schema=MMM_SCHEMA,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    settings = get_migration_settings()
    url = settings.require_database_url()
    validate_migration_target_config(
        db_name=settings.db_name,
        db_port=settings.db_port,
        db_user=settings.db_user,
    )
    connectable = create_engine(
        url,
        poolclass=pool.NullPool,
        connect_args={"application_name": "mmm_migrator"},
    )
    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                include_schemas=True,
                version_table_schema=MMM_SCHEMA,
                transaction_per_migration=False,
            )
            with context.begin_transaction():
                verify_and_assume_schema_owner(
                    connection,
                    expected_db_name=settings.db_name,
                    expected_port=settings.db_port,
                )
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
