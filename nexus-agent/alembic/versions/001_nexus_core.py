"""Create nexus_core schema and core persistence tables.

Revision ID: 001_nexus_core
Revises:
Create Date: 2026-12-03 05:15:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "001_nexus_core"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMA = "nexus_core"


def upgrade() -> None:
    op.execute(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")

    op.create_table(
        "nexus_threads",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("external_thread_id", sa.String(length=120), nullable=True),
        sa.Column("agent_name", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.String(length=120), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="ACTIVE"),
        sa.Column(
            "metadata_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_nexus_threads"),
        sa.UniqueConstraint("external_thread_id", name="uq_nexus_threads_external_thread_id"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_threads_agent_name",
        "nexus_threads",
        ["agent_name"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_threads_user_id",
        "nexus_threads",
        ["user_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_threads_status",
        "nexus_threads",
        ["status"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_threads_created_at",
        "nexus_threads",
        ["created_at"],
        schema=SCHEMA,
    )

    op.create_table(
        "nexus_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("thread_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("tool_calls", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["thread_id"],
            [f"{SCHEMA}.nexus_threads.id"],
            name="fk_nexus_messages_thread_id_nexus_threads",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_nexus_messages"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_messages_thread_id",
        "nexus_messages",
        ["thread_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_messages_role",
        "nexus_messages",
        ["role"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_messages_created_at",
        "nexus_messages",
        ["created_at"],
        schema=SCHEMA,
    )

    op.create_table(
        "nexus_runs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("thread_id", sa.Uuid(), nullable=True),
        sa.Column("agent_name", sa.String(length=64), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("trigger_type", sa.String(length=48), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False, server_default="RUNNING"),
        sa.Column(
            "input_payload",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("output_payload", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["thread_id"],
            [f"{SCHEMA}.nexus_threads.id"],
            name="fk_nexus_runs_thread_id_nexus_threads",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_nexus_runs"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_runs_thread_id",
        "nexus_runs",
        ["thread_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_runs_agent_name",
        "nexus_runs",
        ["agent_name"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_runs_correlation_id",
        "nexus_runs",
        ["correlation_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_runs_trigger_type",
        "nexus_runs",
        ["trigger_type"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_runs_status",
        "nexus_runs",
        ["status"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_runs_started_at",
        "nexus_runs",
        ["started_at"],
        schema=SCHEMA,
    )

    op.create_table(
        "nexus_sops",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("sop_code", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("agent_name", sa.String(length=64), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("content_md", sa.Text(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_nexus_sops"),
        sa.UniqueConstraint("sop_code", name="uq_nexus_sops_sop_code"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_sops_agent_name",
        "nexus_sops",
        ["agent_name"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_sops_is_active",
        "nexus_sops",
        ["is_active"],
        schema=SCHEMA,
    )

    op.create_table(
        "nexus_learnings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("agent_name", sa.String(length=64), nullable=False),
        sa.Column("subject_ref", sa.String(length=120), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("confidence", sa.Numeric(precision=5, scale=4), nullable=False),
        sa.Column("source_run_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["source_run_id"],
            [f"{SCHEMA}.nexus_runs.id"],
            name="fk_nexus_learnings_source_run_id_nexus_runs",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_nexus_learnings"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_learnings_agent_name",
        "nexus_learnings",
        ["agent_name"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_learnings_subject_ref",
        "nexus_learnings",
        ["subject_ref"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_learnings_category",
        "nexus_learnings",
        ["category"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_learnings_created_at",
        "nexus_learnings",
        ["created_at"],
        schema=SCHEMA,
    )

    op.create_table(
        "nexus_token_ledger",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.Uuid(), nullable=True),
        sa.Column("tenant_id", sa.String(length=64), nullable=False),
        sa.Column("agent_name", sa.String(length=64), nullable=False),
        sa.Column("model_name", sa.String(length=120), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("output_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cached_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_php", sa.Numeric(precision=12, scale=4), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["run_id"],
            [f"{SCHEMA}.nexus_runs.id"],
            name="fk_nexus_token_ledger_run_id_nexus_runs",
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_nexus_token_ledger"),
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_token_ledger_run_id",
        "nexus_token_ledger",
        ["run_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_token_ledger_tenant_id",
        "nexus_token_ledger",
        ["tenant_id"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_token_ledger_agent_name",
        "nexus_token_ledger",
        ["agent_name"],
        schema=SCHEMA,
    )
    op.create_index(
        "ix_nexus_core_nexus_token_ledger_created_at",
        "nexus_token_ledger",
        ["created_at"],
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_table("nexus_token_ledger", schema=SCHEMA)
    op.drop_table("nexus_learnings", schema=SCHEMA)
    op.drop_table("nexus_sops", schema=SCHEMA)
    op.drop_table("nexus_runs", schema=SCHEMA)
    op.drop_table("nexus_messages", schema=SCHEMA)
    op.drop_table("nexus_threads", schema=SCHEMA)
    op.execute(f"DROP SCHEMA IF EXISTS {SCHEMA} CASCADE")
