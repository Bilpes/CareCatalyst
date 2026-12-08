"""Database core: naming conventions, portable types and the declarative base.

Schema placement follows blueprint v1.1 section 2 (SQL Server schemas: core,
sales, requirements, architecture, talent, learning, delivery, demo, agents,
approvals, knowledge, audit). Phase 0/1 only creates tables in the schemas it
needs; the remaining schemas exist (created by the initial migration) so later
phases add tables without schema churn.

All UUID primary keys are stored as canonical lowercase UUID strings in
String(36) columns: portable across SQL Server, SQLite and JSON APIs, and
validated at the API boundary by Pydantic.

For tests running on SQLite (which has no schemas), set the environment
variable ``CC_FLAT_SCHEMAS=1`` *before importing this module*: every schema
qualifier is then dropped so the exact same models run on SQLite.
Production/CI runs against SQL Server always use real schemas.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime

from sqlalchemy import MetaData
from sqlalchemy.orm import DeclarativeBase, declared_attr

# Reserved single-tenant identifier. V1 is single-tenant by confirmed decision
# (blueprint v1.1 + build Q&A): the column exists and is populated from day
# one; multi-tenant isolation tests arrive later.
DEFAULT_TENANT_ID = "00000000-0000-0000-0000-000000000001"

NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def schema_for(name: str) -> str | None:
    """Return the SQL Server schema name, or None in flattened (SQLite) mode."""
    return None if os.getenv("CC_FLAT_SCHEMAS") == "1" else name


def fk(target: str) -> str:
    """Flatten a schema-qualified FK target for SQLite mode.

    fk("core.users.id") -> "users.id" when schemas are flattened.
    """
    schema, _, rest = target.partition(".")
    if os.getenv("CC_FLAT_SCHEMAS") == "1":
        return rest
    return f"{schema}.{rest}"


def utcnow() -> datetime:
    """Naive UTC timestamp (stored consistently across SQL Server and SQLite)."""
    return datetime.now(UTC).replace(tzinfo=None)


class Base(DeclarativeBase):
    metadata = MetaData(naming_convention=NAMING_CONVENTION)


class TimestampMixin:
    @declared_attr.directive
    def created_at(cls):  # noqa: N805
        from sqlalchemy import DateTime
        from sqlalchemy.orm import mapped_column

        return mapped_column(DateTime(), nullable=False, default=utcnow)

    @declared_attr.directive
    def updated_at(cls):  # noqa: N805
        from sqlalchemy import DateTime
        from sqlalchemy.orm import mapped_column

        return mapped_column(DateTime(), nullable=False, default=utcnow, onupdate=utcnow)


class VersionMixin:
    """Optimistic concurrency via an explicit integer version (blueprint v1.1:
    "rowversion or another explicit concurrency strategy"). Portable across
    SQL Server and SQLite, unlike native rowversion."""

    @declared_attr.directive
    def version_id(cls):  # noqa: N805
        from sqlalchemy import Integer
        from sqlalchemy.orm import mapped_column

        return mapped_column(Integer, nullable=False, default=1)

    @declared_attr.directive
    def __mapper_args__(cls):  # noqa: N805
        return {"version_id_col": cls.version_id}
