"""Initial mock-bank schemas and 16 core tables.

Revision ID: 001_initial_mock_bank
Revises:
Create Date: 2026-12-02 07:10:00+00:00
"""
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "001_initial_mock_bank"
down_revision: str | Sequence[str] | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SCHEMAS = (
    "mock_mambu_core",
    "mock_los_lending",
    "mock_ops_channels",
    "mock_governance",
)


def upgrade() -> None:
    for schema in SCHEMAS:
        op.execute(f"CREATE SCHEMA IF NOT EXISTS {schema}")

    # --- mock_mambu_core ---
    op.create_table(
        "mambu_clients",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("client_code", sa.String(length=32), nullable=False),
        sa.Column("full_name", sa.String(length=160), nullable=False),
        sa.Column("email", sa.String(length=200), nullable=False),
        sa.Column("phone", sa.String(length=32), nullable=False),
        sa.Column("city", sa.String(length=80), nullable=False),
        sa.Column("branch", sa.String(length=80), nullable=False),
        sa.Column("kyc_status", sa.String(length=32), nullable=False),
        sa.Column("risk_tier", sa.String(length=24), nullable=False),
        sa.Column("philsys_id_masked", sa.String(length=32), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_mambu_clients"),
        sa.UniqueConstraint("email", name="uq_mambu_clients_email"),
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_clients_branch",
        "mambu_clients",
        ["branch"],
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_clients_client_code",
        "mambu_clients",
        ["client_code"],
        unique=True,
        schema="mock_mambu_core",
    )

    op.create_table(
        "mambu_products",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("product_code", sa.String(length=48), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("product_type", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("interest_rate", sa.Numeric(precision=7, scale=4), nullable=False),
        sa.Column("min_balance", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("term_months", sa.Integer(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_mambu_products"),
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_products_product_code",
        "mambu_products",
        ["product_code"],
        unique=True,
        schema="mock_mambu_core",
    )

    op.create_table(
        "mambu_accounts",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("account_number", sa.String(length=48), nullable=False),
        sa.Column("account_last4", sa.String(length=4), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("balance", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("avg_daily_balance_90d", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("notice_hours", sa.Integer(), nullable=True),
        sa.Column("hold_reason", sa.Text(), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["mock_mambu_core.mambu_clients.id"],
            name="fk_mambu_accounts_client_id_mambu_clients",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["mock_mambu_core.mambu_products.id"],
            name="fk_mambu_accounts_product_id_mambu_products",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_mambu_accounts"),
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_accounts_account_last4",
        "mambu_accounts",
        ["account_last4"],
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_accounts_account_number",
        "mambu_accounts",
        ["account_number"],
        unique=True,
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_accounts_client_id",
        "mambu_accounts",
        ["client_id"],
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_accounts_product_id",
        "mambu_accounts",
        ["product_id"],
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_accounts_status",
        "mambu_accounts",
        ["status"],
        schema="mock_mambu_core",
    )

    op.create_table(
        "mambu_transactions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tx_ref", sa.String(length=64), nullable=False),
        sa.Column("account_id", sa.Uuid(), nullable=False),
        sa.Column("tx_type", sa.String(length=16), nullable=False),
        sa.Column("channel", sa.String(length=32), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("counterparty_name", sa.String(length=160), nullable=False),
        sa.Column("counterparty_account", sa.String(length=64), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("balance_after", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["mock_mambu_core.mambu_accounts.id"],
            name="fk_mambu_transactions_account_id_mambu_accounts",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_mambu_transactions"),
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_transactions_account_id",
        "mambu_transactions",
        ["account_id"],
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_transactions_channel",
        "mambu_transactions",
        ["channel"],
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_transactions_occurred_at",
        "mambu_transactions",
        ["occurred_at"],
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_transactions_tx_ref",
        "mambu_transactions",
        ["tx_ref"],
        unique=True,
        schema="mock_mambu_core",
    )

    op.create_table(
        "auth_otp_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("channel", sa.String(length=24), nullable=False),
        sa.Column("purpose", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("device_id", sa.String(length=80), nullable=False),
        sa.Column("ip_address", sa.String(length=45), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["mock_mambu_core.mambu_clients.id"],
            name="fk_auth_otp_events_client_id_mambu_clients",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_auth_otp_events"),
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_auth_otp_events_client_id",
        "auth_otp_events",
        ["client_id"],
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_auth_otp_events_created_at",
        "auth_otp_events",
        ["created_at"],
        schema="mock_mambu_core",
    )

    op.create_table(
        "mambu_loans",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("loan_code", sa.String(length=48), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("principal_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("outstanding_balance", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("interest_rate", sa.Numeric(precision=7, scale=4), nullable=False),
        sa.Column("term_months", sa.Integer(), nullable=False),
        sa.Column("dpd_days", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("disbursed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("next_due_date", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["mock_mambu_core.mambu_clients.id"],
            name="fk_mambu_loans_client_id_mambu_clients",
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["mock_mambu_core.mambu_products.id"],
            name="fk_mambu_loans_product_id_mambu_products",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_mambu_loans"),
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_loans_client_id",
        "mambu_loans",
        ["client_id"],
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_loans_loan_code",
        "mambu_loans",
        ["loan_code"],
        unique=True,
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_loans_product_id",
        "mambu_loans",
        ["product_id"],
        schema="mock_mambu_core",
    )
    op.create_index(
        "ix_mock_mambu_core_mambu_loans_status",
        "mambu_loans",
        ["status"],
        schema="mock_mambu_core",
    )

    # --- mock_los_lending ---
    op.create_table(
        "loan_applications",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("application_code", sa.String(length=32), nullable=False),
        sa.Column("client_id", sa.Uuid(), nullable=False),
        sa.Column("applicant_name", sa.String(length=160), nullable=False),
        sa.Column("branch", sa.String(length=80), nullable=False),
        sa.Column("loan_purpose", sa.String(length=160), nullable=False),
        sa.Column("requested_amount", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("term_months", sa.Integer(), nullable=False),
        sa.Column("monthly_income", sa.Numeric(precision=18, scale=2), nullable=False),
        sa.Column("credit_score", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("blocker_reason", sa.Text(), nullable=True),
        sa.Column("assigned_officer", sa.String(length=120), nullable=True),
        sa.Column("submitted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["client_id"],
            ["mock_mambu_core.mambu_clients.id"],
            name="fk_loan_applications_client_id_mambu_clients",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_loan_applications"),
        schema="mock_los_lending",
    )
    op.create_index(
        "ix_mock_los_lending_loan_applications_application_code",
        "loan_applications",
        ["application_code"],
        unique=True,
        schema="mock_los_lending",
    )
    op.create_index(
        "ix_mock_los_lending_loan_applications_branch",
        "loan_applications",
        ["branch"],
        schema="mock_los_lending",
    )
    op.create_index(
        "ix_mock_los_lending_loan_applications_client_id",
        "loan_applications",
        ["client_id"],
        schema="mock_los_lending",
    )
    op.create_index(
        "ix_mock_los_lending_loan_applications_status",
        "loan_applications",
        ["status"],
        schema="mock_los_lending",
    )

    op.create_table(
        "loan_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("application_id", sa.Uuid(), nullable=False),
        sa.Column("doc_type", sa.String(length=32), nullable=False),
        sa.Column("filename", sa.String(length=160), nullable=False),
        sa.Column("s3_key", sa.String(length=255), nullable=False),
        sa.Column("content_type", sa.String(length=80), nullable=False),
        sa.Column("ocr_quality", sa.String(length=24), nullable=False),
        sa.Column("verified", sa.Boolean(), nullable=False),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["application_id"],
            ["mock_los_lending.loan_applications.id"],
            name="fk_loan_documents_application_id_loan_applications",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_loan_documents"),
        schema="mock_los_lending",
    )
    op.create_index(
        "ix_mock_los_lending_loan_documents_application_id",
        "loan_documents",
        ["application_id"],
        schema="mock_los_lending",
    )

    # --- mock_ops_channels ---
    op.create_table(
        "inbound_emails",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("message_id", sa.String(length=128), nullable=False),
        sa.Column("mailbox", sa.String(length=48), nullable=False),
        sa.Column("sender", sa.String(length=200), nullable=False),
        sa.Column("recipient", sa.String(length=200), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("body_text", sa.Text(), nullable=False),
        sa.Column("has_prompt_injection", sa.Boolean(), nullable=False),
        sa.Column("quarantined", sa.Boolean(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_inbound_emails"),
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_inbound_emails_mailbox",
        "inbound_emails",
        ["mailbox"],
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_inbound_emails_message_id",
        "inbound_emails",
        ["message_id"],
        unique=True,
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_inbound_emails_received_at",
        "inbound_emails",
        ["received_at"],
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_inbound_emails_status",
        "inbound_emails",
        ["status"],
        schema="mock_ops_channels",
    )

    op.create_table(
        "sbom_inventory",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("package_name", sa.String(length=120), nullable=False),
        sa.Column("package_version", sa.String(length=48), nullable=False),
        sa.Column("service_name", sa.String(length=80), nullable=False),
        sa.Column("cve_id", sa.String(length=48), nullable=False),
        sa.Column("severity", sa.String(length=24), nullable=False),
        sa.Column("is_reachable", sa.Boolean(), nullable=False),
        sa.Column("remediation", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("detected_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_sbom_inventory"),
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_sbom_inventory_cve_id",
        "sbom_inventory",
        ["cve_id"],
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_sbom_inventory_package_name",
        "sbom_inventory",
        ["package_name"],
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_sbom_inventory_service_name",
        "sbom_inventory",
        ["service_name"],
        schema="mock_ops_channels",
    )

    op.create_table(
        "api_pat_logs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("token_id", sa.String(length=64), nullable=False),
        sa.Column("service_name", sa.String(length=80), nullable=False),
        sa.Column("actor_email", sa.String(length=200), nullable=False),
        sa.Column("source_ip", sa.String(length=45), nullable=False),
        sa.Column("country_code", sa.String(length=8), nullable=False),
        sa.Column("endpoint", sa.String(length=200), nullable=False),
        sa.Column("http_method", sa.String(length=12), nullable=False),
        sa.Column("status_code", sa.Integer(), nullable=False),
        sa.Column("is_anomalous", sa.Boolean(), nullable=False),
        sa.Column("anomaly_reason", sa.Text(), nullable=True),
        sa.Column("logged_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_api_pat_logs"),
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_api_pat_logs_is_anomalous",
        "api_pat_logs",
        ["is_anomalous"],
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_api_pat_logs_logged_at",
        "api_pat_logs",
        ["logged_at"],
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_api_pat_logs_token_id",
        "api_pat_logs",
        ["token_id"],
        schema="mock_ops_channels",
    )

    op.create_table(
        "bsp_circulars",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("circular_number", sa.String(length=48), nullable=False),
        sa.Column("title", sa.String(length=255), nullable=False),
        sa.Column("category", sa.String(length=64), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("deadline_date", sa.Date(), nullable=False),
        sa.Column("fd_rate_pct", sa.Numeric(precision=5, scale=2), nullable=True),
        sa.Column("s3_key", sa.String(length=255), nullable=False),
        sa.Column("summary", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_bsp_circulars"),
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_bsp_circulars_circular_number",
        "bsp_circulars",
        ["circular_number"],
        unique=True,
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_bsp_circulars_status",
        "bsp_circulars",
        ["status"],
        schema="mock_ops_channels",
    )

    op.create_table(
        "mock_jira_issues",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("issue_key", sa.String(length=32), nullable=False),
        sa.Column("project_key", sa.String(length=24), nullable=False),
        sa.Column("summary", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("issue_type", sa.String(length=32), nullable=False),
        sa.Column("priority", sa.String(length=24), nullable=False),
        sa.Column("status", sa.String(length=32), nullable=False),
        sa.Column("assignee", sa.String(length=120), nullable=True),
        sa.Column("labels", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_mock_jira_issues"),
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_mock_jira_issues_issue_key",
        "mock_jira_issues",
        ["issue_key"],
        unique=True,
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_mock_jira_issues_status",
        "mock_jira_issues",
        ["status"],
        schema="mock_ops_channels",
    )

    op.create_table(
        "mock_teams_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("channel_name", sa.String(length=80), nullable=False),
        sa.Column("sender", sa.String(length=120), nullable=False),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("severity", sa.String(length=24), nullable=False),
        sa.Column("metadata_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_mock_teams_messages"),
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_mock_teams_messages_channel_name",
        "mock_teams_messages",
        ["channel_name"],
        schema="mock_ops_channels",
    )
    op.create_index(
        "ix_mock_ops_channels_mock_teams_messages_posted_at",
        "mock_teams_messages",
        ["posted_at"],
        schema="mock_ops_channels",
    )

    # --- mock_governance ---
    op.create_table(
        "approvals_inbox",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("approval_code", sa.String(length=48), nullable=False),
        sa.Column("action_type", sa.String(length=48), nullable=False),
        sa.Column("policy_name", sa.String(length=120), nullable=False),
        sa.Column("requester", sa.String(length=120), nullable=False),
        sa.Column("target_ref", sa.String(length=120), nullable=False),
        sa.Column("amount", sa.Numeric(precision=18, scale=2), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False),
        sa.Column("decided_by", sa.String(length=120), nullable=True),
        sa.Column("decision_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_approvals_inbox"),
        schema="mock_governance",
    )
    op.create_index(
        "ix_mock_governance_approvals_inbox_action_type",
        "approvals_inbox",
        ["action_type"],
        schema="mock_governance",
    )
    op.create_index(
        "ix_mock_governance_approvals_inbox_approval_code",
        "approvals_inbox",
        ["approval_code"],
        unique=True,
        schema="mock_governance",
    )
    op.create_index(
        "ix_mock_governance_approvals_inbox_created_at",
        "approvals_inbox",
        ["created_at"],
        schema="mock_governance",
    )
    op.create_index(
        "ix_mock_governance_approvals_inbox_status",
        "approvals_inbox",
        ["status"],
        schema="mock_governance",
    )

    op.create_table(
        "audit_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("actor", sa.String(length=120), nullable=False),
        sa.Column("subject_ref", sa.String(length=120), nullable=False),
        sa.Column("policy_name", sa.String(length=120), nullable=True),
        sa.Column("outcome", sa.String(length=32), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_audit_events"),
        schema="mock_governance",
    )
    op.create_index(
        "ix_mock_governance_audit_events_created_at",
        "audit_events",
        ["created_at"],
        schema="mock_governance",
    )
    op.create_index(
        "ix_mock_governance_audit_events_event_type",
        "audit_events",
        ["event_type"],
        schema="mock_governance",
    )
    op.create_index(
        "ix_mock_governance_audit_events_outcome",
        "audit_events",
        ["outcome"],
        schema="mock_governance",
    )
    op.create_index(
        "ix_mock_governance_audit_events_subject_ref",
        "audit_events",
        ["subject_ref"],
        schema="mock_governance",
    )


def downgrade() -> None:
    op.drop_table("audit_events", schema="mock_governance")
    op.drop_table("approvals_inbox", schema="mock_governance")

    op.drop_table("mock_teams_messages", schema="mock_ops_channels")
    op.drop_table("mock_jira_issues", schema="mock_ops_channels")
    op.drop_table("bsp_circulars", schema="mock_ops_channels")
    op.drop_table("api_pat_logs", schema="mock_ops_channels")
    op.drop_table("sbom_inventory", schema="mock_ops_channels")
    op.drop_table("inbound_emails", schema="mock_ops_channels")

    op.drop_table("loan_documents", schema="mock_los_lending")
    op.drop_table("loan_applications", schema="mock_los_lending")

    op.drop_table("mambu_loans", schema="mock_mambu_core")
    op.drop_table("auth_otp_events", schema="mock_mambu_core")
    op.drop_table("mambu_transactions", schema="mock_mambu_core")
    op.drop_table("mambu_accounts", schema="mock_mambu_core")
    op.drop_table("mambu_products", schema="mock_mambu_core")
    op.drop_table("mambu_clients", schema="mock_mambu_core")

    for schema in reversed(SCHEMAS):
        op.execute(f"DROP SCHEMA IF EXISTS {schema}")
