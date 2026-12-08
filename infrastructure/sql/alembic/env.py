"""Alembic environment for CareCatalyst (SQL Server, schema-aware).

The database URL comes from the environment (see apps/api/settings.py), never
from this file. Run migrations with the least-privilege migration login
(carecatalyst_migrate) — the runtime application login has no DDL rights.
"""

from __future__ import annotations

import os
import sys
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "..")))

import domain.agents.models  # noqa: E402, F401
import domain.approvals.models  # noqa: E402, F401
import domain.audit.models  # noqa: E402, F401
import domain.core.models  # noqa: E402, F401
import domain.knowledge.models  # noqa: E402, F401
import domain.sales.models  # noqa: E402, F401
from domain.db import Base  # noqa: E402

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

database_url = os.getenv("DATABASE_URL")
if database_url:
    config.set_main_option("sqlalchemy.url", database_url)

target_metadata = Base.metadata

ALL_SCHEMAS = [
    "core", "sales", "requirements", "architecture", "talent", "learning",
    "delivery", "demo", "agents", "approvals", "knowledge", "audit",
]


def include_name(name, type_, parent_names):
    if type_ == "schema":
        return name in ALL_SCHEMAS
    return True


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        include_schemas=True,
        include_name=include_name,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            include_schemas=True,
            include_name=include_name,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
