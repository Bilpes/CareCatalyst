"""Phase 0+1 initial schema: 12 SQL Server schemas and the core platform tables.

Revision ID: 0001_initial
Revises:
Create Date: 2026-12-07

Creates all blueprint-v1.1 schemas (even those whose tables arrive in later
phases) plus the Phase 0/1 tables: identity/RBAC (core), opportunities
(sales), document catalogue and ingestion jobs (knowledge), workflow runs,
agent events and LangGraph checkpoints (agents), approval policies/requests
(approvals) and the append-only audit trail (audit).
"""

from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ALL_SCHEMAS = [
    "core", "sales", "requirements", "architecture", "talent", "learning",
    "delivery", "demo", "agents", "approvals", "knowledge", "audit",
]


def _ensure_schemas() -> None:
    for schema in ALL_SCHEMAS:
        op.execute(
            f"IF NOT EXISTS (SELECT 1 FROM sys.schemas WHERE name = "
            f"N'{schema}') EXEC('CREATE SCHEMA [{schema}]')"
        )


def upgrade() -> None:
    _ensure_schemas()
    guid = lambda: sa.String(length=36)  # noqa: E731

    # ------------------------------------------------------------------ core
    op.create_table(
        "users",
        sa.Column("id", guid(), nullable=False),
        sa.Column("tenant_id", guid(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("password_hash", sa.String(length=128), nullable=False),
        sa.Column("full_name", sa.String(length=255), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_users")),
        sa.UniqueConstraint("email", name=op.f("uq_users_email")),
    )
    op.create_index(op.f("ix_users_tenant_id"), "users", ["tenant_id"], schema="core")
    op.create_table(
        "roles",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("description", sa.String(length=512), nullable=True),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_roles")),
    )
    op.create_table(
        "permissions",
        sa.Column("key", sa.String(length=64), nullable=False),
        sa.Column("description", sa.String(length=512), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_permissions")),
    )
    op.create_table(
        "role_permissions",
        sa.Column("role_key", sa.String(length=64), nullable=False),
        sa.Column("permission_key", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(
            ["permission_key"], ["core.permissions.key"],
            name=op.f("fk_role_permissions_permission_key_permissions"),
        ),
        sa.ForeignKeyConstraint(
            ["role_key"], ["core.roles.key"],
            name=op.f("fk_role_permissions_role_key_roles"),
        ),
        sa.PrimaryKeyConstraint("role_key", "permission_key",
                                name=op.f("pk_role_permissions")),
    )
    op.create_table(
        "user_roles",
        sa.Column("user_id", guid(), nullable=False),
        sa.Column("role_key", sa.String(length=64), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["core.users.id"],
                                name=op.f("fk_user_roles_user_id_users")),
        sa.ForeignKeyConstraint(["role_key"], ["core.roles.key"],
                                name=op.f("fk_user_roles_role_key_roles")),
        sa.PrimaryKeyConstraint("user_id", "role_key", name=op.f("pk_user_roles")),
    )
    op.create_table(
        "sessions",
        sa.Column("id", guid(), nullable=False),
        sa.Column("user_id", guid(), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
        sa.Column("revoked_at", sa.DateTime(), nullable=True),
        sa.Column("last_seen_at", sa.DateTime(), nullable=True),
        sa.Column("ip_address", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=512), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["core.users.id"],
                                name=op.f("fk_sessions_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sessions")),
        sa.UniqueConstraint("token_hash", name=op.f("uq_sessions_token_hash")),
    )
    op.create_index(op.f("ix_sessions_user_id"), "sessions", ["user_id"],
                    schema="core")
    op.create_table(
        "system_settings",
        sa.Column("key", sa.String(length=128), nullable=False),
        sa.Column("value_json", sa.UnicodeText(), nullable=True),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("key", name=op.f("pk_system_settings")),
    )

    # ----------------------------------------------------------------- sales
    op.create_table(
        "accounts",
        sa.Column("id", guid(), nullable=False),
        sa.Column("tenant_id", guid(), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("industry", sa.String(length=128), nullable=True),
        sa.Column("notes", sa.UnicodeText(), nullable=True),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_accounts")),
    )
    op.create_index(op.f("ix_accounts_tenant_id"), "accounts", ["tenant_id"],
                    schema="sales")
    op.create_index(op.f("ix_accounts_name"), "accounts", ["name"], schema="sales")
    op.create_table(
        "opportunities",
        sa.Column("id", guid(), nullable=False),
        sa.Column("tenant_id", guid(), nullable=False),
        sa.Column("account_id", guid(), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("description", sa.UnicodeText(), nullable=True),
        sa.Column("stage", sa.String(length=32), nullable=False),
        sa.Column("confidentiality", sa.String(length=32), nullable=False),
        sa.Column("owner_user_id", guid(), nullable=True),
        sa.Column("deadline", sa.Date(), nullable=True),
        sa.Column("blocked_reason", sa.UnicodeText(), nullable=True),
        sa.Column("blocked_owner_user_id", guid(), nullable=True),
        sa.Column("blocked_next_action", sa.UnicodeText(), nullable=True),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["account_id"], ["sales.accounts.id"],
                                name=op.f("fk_opportunities_account_id_accounts")),
        sa.ForeignKeyConstraint(["blocked_owner_user_id"], ["core.users.id"],
                                name=op.f("fk_opportunities_blocked_owner_user_id_users")),
        sa.ForeignKeyConstraint(["owner_user_id"], ["core.users.id"],
                                name=op.f("fk_opportunities_owner_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_opportunities")),
        sa.UniqueConstraint("account_id", "title",
                            name="uq_opportunities_account_title"),
    )
    op.create_index(op.f("ix_opportunities_tenant_id"), "opportunities",
                    ["tenant_id"], schema="sales")
    op.create_index(op.f("ix_opportunities_stage"), "opportunities", ["stage"],
                    schema="sales")

    # ------------------------------------------------------------- knowledge
    op.create_table(
        "source_documents",
        sa.Column("id", guid(), nullable=False),
        sa.Column("tenant_id", guid(), nullable=False),
        sa.Column("opportunity_id", guid(), nullable=False),
        sa.Column("original_filename", sa.String(length=512), nullable=False),
        sa.Column("storage_key", sa.String(length=1024), nullable=False),
        sa.Column("content_hash", sa.String(length=64), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("mime_type", sa.String(length=128), nullable=True),
        sa.Column("file_extension", sa.String(length=16), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("classification", sa.String(length=32), nullable=False),
        sa.Column("extraction_status", sa.String(length=32), nullable=False),
        sa.Column("extraction_error", sa.UnicodeText(), nullable=True),
        sa.Column("uploader_user_id", guid(), nullable=True),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["opportunity_id"], ["sales.opportunities.id"],
            name=op.f("fk_source_documents_opportunity_id_opportunities")),
        sa.ForeignKeyConstraint(
            ["uploader_user_id"], ["core.users.id"],
            name=op.f("fk_source_documents_uploader_user_id_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_source_documents")),
        sa.UniqueConstraint("opportunity_id", "content_hash",
                            name="uq_source_documents_opp_hash"),
    )
    op.create_index(op.f("ix_source_documents_content_hash"), "source_documents",
                    ["content_hash"], schema="knowledge")
    op.create_table(
        "ingestion_jobs",
        sa.Column("id", guid(), nullable=False),
        sa.Column("tenant_id", guid(), nullable=False),
        sa.Column("source_document_id", guid(), nullable=False),
        sa.Column("job_type", sa.String(length=64), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("max_attempts", sa.Integer(), nullable=False),
        sa.Column("run_at", sa.DateTime(), nullable=False),
        sa.Column("claimed_at", sa.DateTime(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("last_error", sa.UnicodeText(), nullable=True),
        sa.Column("result_json", sa.UnicodeText(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_document_id"], ["knowledge.source_documents.id"],
            name=op.f("fk_ingestion_jobs_source_document_id_source_documents")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_ingestion_jobs")),
    )
    op.create_index(op.f("ix_ingestion_jobs_status"), "ingestion_jobs",
                    ["status"], schema="knowledge")

    # ---------------------------------------------------------------- agents
    op.create_table(
        "workflow_runs",
        sa.Column("id", guid(), nullable=False),
        sa.Column("tenant_id", guid(), nullable=False),
        sa.Column("workflow_type", sa.String(length=64), nullable=False),
        sa.Column("entity_type", sa.String(length=64), nullable=True),
        sa.Column("entity_id", guid(), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("correlation_id", guid(), nullable=True),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.Column("error", sa.UnicodeText(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workflow_runs")),
    )
    op.create_index(op.f("ix_workflow_runs_workflow_type"), "workflow_runs",
                    ["workflow_type"], schema="agents")
    op.create_table(
        "agent_events",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                  sa.Identity(), nullable=False),
        sa.Column("workflow_run_id", guid(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("agent", sa.String(length=64), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=True),
        sa.Column("payload_json", sa.UnicodeText(), nullable=True),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workflow_run_id"], ["agents.workflow_runs.id"],
            name=op.f("fk_agent_events_workflow_run_id_workflow_runs")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_agent_events")),
    )
    op.create_table(
        "checkpoints",
        sa.Column("thread_id", sa.String(length=150), nullable=False),
        sa.Column("checkpoint_ns", sa.String(length=150), nullable=False),
        sa.Column("checkpoint_id", sa.String(length=150), nullable=False),
        sa.Column("parent_checkpoint_id", sa.String(length=150), nullable=True),
        sa.Column("type", sa.String(length=64), nullable=False),
        sa.Column("checkpoint", sa.LargeBinary(), nullable=False),
        sa.Column("checkpoint_metadata", sa.LargeBinary(), nullable=False),
        sa.PrimaryKeyConstraint("thread_id", "checkpoint_ns", "checkpoint_id",
                                name=op.f("pk_checkpoints")),
    )
    op.create_table(
        "checkpoint_writes",
        sa.Column("thread_id", sa.String(length=150), nullable=False),
        sa.Column("checkpoint_ns", sa.String(length=150), nullable=False),
        sa.Column("checkpoint_id", sa.String(length=150), nullable=False),
        sa.Column("task_id", sa.String(length=150), nullable=False),
        sa.Column("idx", sa.Integer(), nullable=False),
        sa.Column("channel", sa.String(length=150), nullable=False),
        sa.Column("type", sa.String(length=64), nullable=False),
        sa.Column("task_path", sa.String(length=512), nullable=True),
        sa.Column("blob", sa.LargeBinary(), nullable=False),
        sa.PrimaryKeyConstraint("thread_id", "checkpoint_ns", "checkpoint_id",
                                "task_id", "idx", name=op.f("pk_checkpoint_writes")),
    )

    # ------------------------------------------------------------- approvals
    op.create_table(
        "approval_policies",
        sa.Column("id", guid(), nullable=False),
        sa.Column("action_key", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("required_roles_json", sa.UnicodeText(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_policies")),
        sa.UniqueConstraint("action_key", name=op.f("uq_approval_policies_action_key")),
    )
    op.create_table(
        "approval_requests",
        sa.Column("id", guid(), nullable=False),
        sa.Column("tenant_id", guid(), nullable=False),
        sa.Column("action_key", sa.String(length=64), nullable=False),
        sa.Column("artefact_type", sa.String(length=64), nullable=False),
        sa.Column("artefact_id", guid(), nullable=False),
        sa.Column("artefact_version", sa.Integer(), nullable=False),
        sa.Column("requested_by", guid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("decided_by", guid(), nullable=True),
        sa.Column("decision", sa.String(length=16), nullable=True),
        sa.Column("comments", sa.UnicodeText(), nullable=True),
        sa.Column("decided_at", sa.DateTime(), nullable=True),
        sa.Column("policy_version", sa.Integer(), nullable=False),
        sa.Column("version_id", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["decided_by"], ["core.users.id"],
                                name=op.f("fk_approval_requests_decided_by_users")),
        sa.ForeignKeyConstraint(["requested_by"], ["core.users.id"],
                                name=op.f("fk_approval_requests_requested_by_users")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_approval_requests")),
    )
    op.create_index(op.f("ix_approval_requests_action_key"), "approval_requests",
                    ["action_key"], schema="approvals")
    op.create_index(op.f("ix_approval_requests_status"), "approval_requests",
                    ["status"], schema="approvals")

    # ----------------------------------------------------------------- audit
    op.create_table(
        "audit_events",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
                  sa.Identity(), nullable=False),
        sa.Column("tenant_id", guid(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("actor_type", sa.String(length=16), nullable=False),
        sa.Column("actor_id", guid(), nullable=True),
        sa.Column("action", sa.String(length=128), nullable=False),
        sa.Column("target_type", sa.String(length=64), nullable=True),
        sa.Column("target_id", sa.String(length=128), nullable=True),
        sa.Column("outcome", sa.String(length=16), nullable=False),
        sa.Column("correlation_id", guid(), nullable=True),
        sa.Column("details_json", sa.UnicodeText(), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_audit_events")),
    )
    op.create_index(op.f("ix_audit_events_occurred_at"), "audit_events",
                    ["occurred_at"], schema="audit")
    op.create_index(op.f("ix_audit_events_action"), "audit_events", ["action"],
                    schema="audit")
    op.create_index(op.f("ix_audit_events_correlation_id"), "audit_events",
                    ["correlation_id"], schema="audit")


def downgrade() -> None:
    for table, schema in [
        ("audit_events", "audit"),
        ("approval_requests", "approvals"),
        ("approval_policies", "approvals"),
        ("checkpoint_writes", "agents"),
        ("checkpoints", "agents"),
        ("agent_events", "agents"),
        ("workflow_runs", "agents"),
        ("ingestion_jobs", "knowledge"),
        ("source_documents", "knowledge"),
        ("opportunities", "sales"),
        ("accounts", "sales"),
        ("system_settings", "core"),
        ("sessions", "core"),
        ("user_roles", "core"),
        ("role_permissions", "core"),
        ("permissions", "core"),
        ("roles", "core"),
        ("users", "core"),
    ]:
        op.drop_table(table, schema=schema)
