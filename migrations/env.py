
from logging.config import fileConfig

from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from alembic import context

from app.core.config import settings
from app.db.database import Base

import app.models  # noqa: F401


config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# Indexes defined only in hand-written SQL migrations.
SQL_ONLY_INDEXES = {"ix_documents_company_supplier_norm"}


def include_object(obj, name, type_, reflected, compare_to):
    return not (type_ == "index" and name in SQL_ONLY_INDEXES)


def run_migrations_offline():
    context.configure(
        url=settings.sqlalchemy_migration_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
                include_object=include_object,
    )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    connectable = create_engine(
        settings.sqlalchemy_migration_url,
        poolclass=NullPool,
        pool_pre_ping=True,
    )

    try:
        with connectable.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                include_object=include_object,
            )

            with context.begin_transaction():
                context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
