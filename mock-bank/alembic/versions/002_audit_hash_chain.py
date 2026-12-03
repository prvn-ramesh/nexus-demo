"""Add audit hash-chain columns and account hold expiration timestamp.

Revision ID: 002_audit_hash_chain
Revises: 001_initial_mock_bank
Create Date: 2026-12-02 07:15:00+00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "002_audit_hash_chain"
down_revision: str | Sequence[str] | None = "001_initial_mock_bank"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "audit_events",
        sa.Column("correlation_id", sa.String(length=64), nullable=False, server_default=""),
        schema="mock_governance",
    )
    op.add_column(
        "audit_events",
        sa.Column("payload_hash", sa.String(length=64), nullable=False, server_default=""),
        schema="mock_governance",
    )
    op.add_column(
        "audit_events",
        sa.Column("prev_hash", sa.String(length=64), nullable=False, server_default=""),
        schema="mock_governance",
    )
    op.create_index(
        "ix_mock_governance_audit_events_correlation_id",
        "audit_events",
        ["correlation_id"],
        schema="mock_governance",
    )

    op.add_column(
        "mambu_accounts",
        sa.Column("hold_expires_at", sa.DateTime(timezone=True), nullable=True),
        schema="mock_mambu_core",
    )


def downgrade() -> None:
    op.drop_column("mambu_accounts", "hold_expires_at", schema="mock_mambu_core")

    op.drop_index(
        "ix_mock_governance_audit_events_correlation_id",
        table_name="audit_events",
        schema="mock_governance",
    )
    op.drop_column("audit_events", "prev_hash", schema="mock_governance")
    op.drop_column("audit_events", "payload_hash", schema="mock_governance")
    op.drop_column("audit_events", "correlation_id", schema="mock_governance")
