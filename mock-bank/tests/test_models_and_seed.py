import importlib.util
import io
import sys
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config

from core.entities import (
    Account,
    ApprovalItem,
    AuditEvent,
    BspCircular,
    Client,
    InboundEmail,
    LoanApplication,
    LoanDocument,
    SbomFinding,
)
from core.interfaces import IArtifactStore, IMailboxPort
from infrastructure.mail.mailpit_client import MailpitClient
from infrastructure.postgresql import models as _models  # noqa: F401
from infrastructure.postgresql.base import Base
from infrastructure.storage.s3_artifact_store import S3ArtifactStore

MOCK_BANK_ROOT = Path(__file__).resolve().parents[1]


def _load_seed_module():
    spec = importlib.util.spec_from_file_location(
        "seed_mock_bank",
        MOCK_BANK_ROOT / "scripts" / "seed_mock_bank.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["seed_mock_bank"] = module
    spec.loader.exec_module(module)
    return module


_seed_mod = _load_seed_module()
build_seed_dataset = _seed_mod.build_seed_dataset
render_pdf_bytes = _seed_mod.render_pdf_bytes

EXPECTED_TABLES_BY_SCHEMA = {
    "mock_mambu_core": {
        "mambu_clients",
        "mambu_products",
        "mambu_accounts",
        "mambu_transactions",
        "auth_otp_events",
        "mambu_loans",
    },
    "mock_los_lending": {
        "loan_applications",
        "loan_documents",
    },
    "mock_ops_channels": {
        "inbound_emails",
        "sbom_inventory",
        "api_pat_logs",
        "bsp_circulars",
        "mock_jira_issues",
        "mock_teams_messages",
    },
    "mock_governance": {
        "approvals_inbox",
        "audit_events",
    },
}


def test_metadata_contains_all_16_tables_across_4_schemas() -> None:
    expected_full_names = {
        f"{schema}.{table}"
        for schema, tables in EXPECTED_TABLES_BY_SCHEMA.items()
        for table in tables
    }
    assert len(expected_full_names) == 16
    assert set(Base.metadata.tables.keys()) == expected_full_names


def test_alembic_offline_sql_creates_schemas_and_tables() -> None:
    sql_buffer = io.StringIO()
    cfg = Config(str(MOCK_BANK_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(MOCK_BANK_ROOT / "alembic"))
    cfg.output_buffer = sql_buffer

    command.upgrade(cfg, "head", sql=True)
    sql = sql_buffer.getvalue()

    for schema, tables in EXPECTED_TABLES_BY_SCHEMA.items():
        assert f"CREATE SCHEMA IF NOT EXISTS {schema};" in sql
        for table in tables:
            assert f"CREATE TABLE {schema}.{table}" in sql


def test_seed_dataset_deterministic_and_complete() -> None:
    ds1 = build_seed_dataset()
    ds2 = build_seed_dataset()

    # Deterministic IDs and counts
    assert len(ds1.clients) >= 100
    assert len(ds1.accounts) >= 100
    assert [c.id for c in ds1.clients] == [c.id for c in ds2.clients]
    assert all(a.currency == "PHP" for a in ds1.accounts)

    # 90-day baselines across all 5 channels
    channels = {tx.channel for tx in ds1.transactions}
    assert channels == {"INSTAPAY", "PESONET", "GCASH", "INTERNAL_SWEEP", "OTC"}
    assert len(ds1.loans) >= 10
    assert len(ds1.otp_events) >= 20

    # Flagship accounts: ••••4471 (₱30 avg baseline + mule fan-out) & ••••3157 (BSF 4-hr notice)
    by_last4 = {a.account_last4: a for a in ds1.accounts}
    acct_4471 = by_last4["4471"]
    assert acct_4471.avg_daily_balance_90d == Decimal("30.00")
    txs_4471 = [tx for tx in ds1.transactions if tx.account_id == acct_4471.id]
    assert any(tx.channel == "INSTAPAY" and tx.amount == Decimal("1240000.00") for tx in txs_4471)
    assert sum(1 for tx in txs_4471 if tx.channel == "GCASH" and tx.tx_type == "DEBIT") >= 9

    acct_3157 = by_last4["3157"]
    assert acct_3157.notice_hours == 4

    # 25 loan applications across Makati/Cebu/Davao & required statuses
    assert len(ds1.loan_applications) == 25
    assert {app.branch for app in ds1.loan_applications} == {"Makati", "Cebu", "Davao"}
    statuses = {app.status for app in ds1.loan_applications}
    assert {"DOCS_MISSING", "OFFICER_HITL", "SANCTIONS_HOLD"}.issubset(statuses)

    apps_by_code = {app.application_code: app for app in ds1.loan_applications}
    ln77412 = apps_by_code["LN-77412"]
    ln77412_docs = [d for d in ds1.loan_documents if d.application_id == ln77412.id]
    assert {d.filename for d in ln77412_docs} == {
        "philsys_blurry.pdf",
        "payslip_oct.pdf",
        "itr_2025.pdf",
    }

    # SBOM reachable CVE across 3 services
    paygate_cves = [
        f
        for f in ds1.sbom_inventory
        if f.package_name == "paygate-sdk" and f.package_version == "2.4.0" and f.is_reachable
    ]
    assert len({f.service_name for f in paygate_cves}) == 3

    # Anomalous foreign-IP PAT logs
    anomalous_pats = [p for p in ds1.api_pat_logs if p.is_anomalous]
    assert len(anomalous_pats) >= 1
    assert all(p.country_code != "PH" for p in anomalous_pats)

    # BSP-2026-88 FD 7.25% + 14-day deadline + PDF
    bsp_map = {b.circular_number: b for b in ds1.bsp_circulars}
    bsp_88 = bsp_map["BSP-2026-88"]
    assert bsp_88.fd_rate_pct == Decimal("7.25")
    assert bsp_88.deadline_date == bsp_88.effective_date + timedelta(days=14)
    assert bsp_88.s3_key in ds1.pdf_artifacts

    # Initial mailbox coverage including 1 prompt-injection test email
    mailboxes = {e.mailbox for e in ds1.inbound_emails}
    assert mailboxes == {"FRAUD_BSF", "LOAN_DESK", "BSP_COMPLIANCE"}
    injections = [e for e in ds1.inbound_emails if e.has_prompt_injection]
    assert len(injections) == 1
    assert injections[0].mailbox == "LOAN_DESK"

    # Real PDFs generated via reportlab
    for doc in ln77412_docs:
        assert ds1.pdf_artifacts[doc.s3_key].startswith(b"%PDF-")
    assert ds1.pdf_artifacts[bsp_88.s3_key].startswith(b"%PDF-")
    assert render_pdf_bytes("Smoke PDF", ["Line 1"]).startswith(b"%PDF-")

    # Core entity mapping from ORM models works cleanly
    assert Client.model_validate(ds1.clients[0]).client_code == "CLI-0001"
    assert Account.model_validate(acct_4471).account_last4 == "4471"
    assert LoanApplication.model_validate(ln77412).application_code == "LN-77412"
    assert LoanDocument.model_validate(ln77412_docs[0]).s3_key.startswith("loan-docs/LN-77412/")
    assert SbomFinding.model_validate(paygate_cves[0]).package_name == "paygate-sdk"
    assert BspCircular.model_validate(bsp_88).circular_number == "BSP-2026-88"
    assert InboundEmail.model_validate(injections[0]).has_prompt_injection is True
    assert ApprovalItem.model_validate(ds1.approvals[0]).approval_code == "APR-24118"
    assert AuditEvent.model_validate(ds1.audit_events[0]).event_type == "SYSTEM_SEED"


async def test_storage_and_mail_adapters_fail_closed_validation() -> None:
    class _FakeS3Client:
        pass

    store = S3ArtifactStore(client=_FakeS3Client())
    assert isinstance(store, IArtifactStore)
    with pytest.raises(ValueError, match="object key"):
        await store.put_bytes("   ", b"data")
    with pytest.raises(ValueError, match="object key"):
        await store.get_bytes("")

    mailbox = MailpitClient()
    assert isinstance(mailbox, IMailboxPort)
    with pytest.raises(ValueError, match="Recipient"):
        await mailbox.send_email(to_addr="  ", subject="Hello", body_text="Body")
    with pytest.raises(ValueError, match="subject"):
        await mailbox.send_email(to_addr="ops@unobank-demo.ph", subject="", body_text="Body")
