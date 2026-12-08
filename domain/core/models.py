"""Core identity and application configuration (SQL schema: core)."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, String, UnicodeText
from sqlalchemy.orm import Mapped, mapped_column, relationship

from domain.db import Base, TimestampMixin, VersionMixin, fk, schema_for, utcnow

if TYPE_CHECKING:
    from domain.core.models import Role


class User(TimestampMixin, VersionMixin, Base):
    __tablename__ = "users"
    __table_args__ = {"schema": schema_for("core")}

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tenant_id: Mapped[str] = mapped_column(String(36), nullable=False, index=True)
    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    full_name: Mapped[str] = mapped_column(String(255), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    role_links: Mapped[list[UserRole]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )

    @property
    def roles(self) -> list[Role]:
        return [link.role for link in self.role_links]


class Role(Base):
    __tablename__ = "roles"
    __table_args__ = {"schema": schema_for("core")}

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(String(512))

    permission_links: Mapped[list[RolePermission]] = relationship(
        back_populates="role", cascade="all, delete-orphan"
    )

    @property
    def permissions(self) -> list[str]:
        return [link.permission_key for link in self.permission_links]


class Permission(Base):
    __tablename__ = "permissions"
    __table_args__ = {"schema": schema_for("core")}

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    description: Mapped[str] = mapped_column(String(512), nullable=False)


class RolePermission(Base):
    __tablename__ = "role_permissions"
    __table_args__ = {"schema": schema_for("core")}

    role_key: Mapped[str] = mapped_column(
        ForeignKey(fk("core.roles.key")), primary_key=True
    )
    permission_key: Mapped[str] = mapped_column(
        ForeignKey(fk("core.permissions.key")), primary_key=True
    )
    role: Mapped[Role] = relationship(back_populates="permission_links")


class UserRole(Base):
    __tablename__ = "user_roles"
    __table_args__ = {"schema": schema_for("core")}

    user_id: Mapped[str] = mapped_column(
        ForeignKey(fk("core.users.id")), primary_key=True
    )
    role_key: Mapped[str] = mapped_column(ForeignKey(fk("core.roles.key")), primary_key=True)
    user: Mapped[User] = relationship(back_populates="role_links")
    role: Mapped[Role] = relationship()


class UserSession(TimestampMixin, Base):
    __tablename__ = "sessions"
    __table_args__ = {"schema": schema_for("core")}

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    user_id: Mapped[str] = mapped_column(
        ForeignKey(fk("core.users.id")), nullable=False, index=True
    )
    # Only the SHA-256 hash of the session token is stored; the raw token
    # exists only in the user's HttpOnly cookie.
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime())
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime())
    ip_address: Mapped[str | None] = mapped_column(String(64))
    user_agent: Mapped[str | None] = mapped_column(String(512))


class SystemSetting(Base):
    __tablename__ = "system_settings"
    __table_args__ = {"schema": schema_for("core")}

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[str | None] = mapped_column(UnicodeText)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(), nullable=False, default=utcnow, onupdate=utcnow
    )
