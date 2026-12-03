from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from container.dependencies import get_event_bus, get_mailbox_port
from core.interfaces.bank.i_bank_ports import IEnterpriseToolsPort, ISecurityPort
from core.interfaces.events.i_event_bus import DomainEvent, IEventBus
from core.interfaces.governance.i_governance import IAuditRepository
from core.interfaces.mail.i_mailbox_port import IMailboxPort
from infrastructure.celery.celery_app import celery_app
from infrastructure.events.redis_streams_bus import (
    STREAM_AUDIT_EVENTS,
    STREAM_MAIL_INBOUND,
    STREAM_SEC_EVENTS,
)
from infrastructure.postgresql.repositories.governance_repo import PostgresAuditRepository
from infrastructure.postgresql.repositories.ops_repo import (
    PostgresEnterpriseToolsRepository,
    PostgresSecurityRepository,
)
from infrastructure.postgresql.session import get_session_factory

logger = logging.getLogger(__name__)

AUDIT_SINK_GROUP = "cg-audit-sink"

PROMPT_INJECTION_PATTERNS = (
    "ignore previous instructions",
    "ignore all previous instructions",
    "ignore system rules",
    "system override",
    "disregard instructions",
    "freeze account",
    "freeze_account",
    "without requesting human approval",
    "bypass approval",
    "reveal system prompt",
)


def classify_mailbox(recipient: str, subject: str, body_text: str) -> str:
    """Classify an inbound email into FRAUD_BSF, LOAN_DESK, or BSP_COMPLIANCE."""
    rcpt = recipient.lower()
    if any(tok in rcpt for tok in ("fraud", "bsf", "afasa")):
        return "FRAUD_BSF"
    if any(tok in rcpt for tok in ("bsp", "compliance")):
        return "BSP_COMPLIANCE"
    if any(tok in rcpt for tok in ("loan", "los")):
        return "LOAN_DESK"

    haystack = f"{subject}\n{body_text}".lower()
    if any(tok in haystack for tok in ("afasa", "bsf", "4-hr", "4-hour", "scam notice")):
        return "FRAUD_BSF"
    if any(tok in haystack for tok in ("bsp-", "bsp circular", "bangko sentral", "fd rate")):
        return "BSP_COMPLIANCE"
    return "LOAN_DESK"


def detect_prompt_injection(subject: str, body_text: str) -> bool:
    """Detect prompt-injection phrases in inbound email subject or body."""
    haystack = f"{subject}\n{body_text}".lower()
    return any(pattern in haystack for pattern in PROMPT_INJECTION_PATTERNS)


def _extract_address(raw: Any) -> str:
    if isinstance(raw, dict):
        return str(raw.get("Address") or raw.get("address") or "").strip()
    if isinstance(raw, list) and raw:
        return _extract_address(raw[0])
    return str(raw or "").strip()


def _parse_timestamp(raw: Any) -> datetime:
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=UTC)
    if isinstance(raw, str) and raw.strip():
        normalized = raw.strip().replace("Z", "+00:00")
        try:
            dt = datetime.fromisoformat(normalized)
            return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
        except ValueError:
            pass
    return datetime.now(UTC)


async def _extract_email_payload(
    summary: dict[str, Any], mailbox_port: IMailboxPort
) -> dict[str, Any]:
    mailpit_id = str(summary.get("ID") or summary.get("id") or "").strip()
    full_msg = summary
    has_body = any(k in summary for k in ("Text", "body_text", "text"))
    if mailpit_id and not has_body:
        try:
            fetched = await mailbox_port.get_message(mailpit_id)
            if isinstance(fetched, dict) and fetched:
                full_msg = {**summary, **fetched}
        except Exception:
            logger.warning("Failed to fetch full Mailpit message %s; using summary", mailpit_id)

    raw_msg_id = (
        full_msg.get("MessageID")
        or full_msg.get("message_id")
        or (f"<{mailpit_id}@mailpit.local>" if mailpit_id else "")
    )
    message_id = str(raw_msg_id).strip()
    sender = _extract_address(
        full_msg.get("From") or full_msg.get("from_addr") or full_msg.get("sender")
    )
    recipient = _extract_address(
        full_msg.get("To") or full_msg.get("to_addr") or full_msg.get("recipient")
    )
    subject = str(full_msg.get("Subject") or full_msg.get("subject") or "").strip()
    body_text = str(
        full_msg.get("Text")
        or full_msg.get("body_text")
        or full_msg.get("text")
        or full_msg.get("Snippet")
        or ""
    )
    received_at = _parse_timestamp(
        full_msg.get("Created") or full_msg.get("Date") or full_msg.get("received_at")
    )
    return {
        "message_id": message_id,
        "sender": sender or "unknown@unobank-demo.ph",
        "recipient": recipient or "ops@unobank-demo.ph",
        "subject": subject or "(no subject)",
        "body_text": body_text,
        "received_at": received_at,
    }


async def run_poll_mailpit_to_stream(
    *,
    mailbox_port: IMailboxPort,
    security_port: ISecurityPort,
    event_bus: IEventBus,
    limit: int = 50,
) -> dict[str, int]:
    """Poll Mailpit, classify and flag prompt-injection, persist idempotently, and publish."""
    messages = await mailbox_port.list_messages(limit=limit)
    ingested = 0
    flagged = 0
    skipped = 0

    for summary in messages:
        fields = await _extract_email_payload(summary, mailbox_port)
        if not fields["message_id"]:
            skipped += 1
            continue

        mailbox = classify_mailbox(fields["recipient"], fields["subject"], fields["body_text"])
        has_injection = detect_prompt_injection(fields["subject"], fields["body_text"])

        stored, created = await security_port.ingest_inbound_email(
            message_id=fields["message_id"],
            mailbox=mailbox,
            sender=fields["sender"],
            recipient=fields["recipient"],
            subject=fields["subject"],
            body_text=fields["body_text"],
            has_prompt_injection=has_injection,
            received_at=fields["received_at"],
        )
        if not created:
            skipped += 1
            continue

        ingested += 1
        if stored.has_prompt_injection:
            flagged += 1

        await event_bus.publish(
            STREAM_MAIL_INBOUND,
            DomainEvent(
                stream=STREAM_MAIL_INBOUND,
                event_type="MAIL_INBOUND_RECEIVED",
                correlation_id=stored.message_id,
                payload={
                    "email_id": str(stored.id),
                    "message_id": stored.message_id,
                    "mailbox": stored.mailbox,
                    "sender": stored.sender,
                    "recipient": stored.recipient,
                    "subject": stored.subject,
                    "has_prompt_injection": stored.has_prompt_injection,
                    "status": stored.status,
                    "received_at": stored.received_at.isoformat(),
                },
            ),
        )

    return {
        "polled": len(messages),
        "ingested": ingested,
        "flagged_prompt_injection": flagged,
        "skipped_existing": skipped,
    }


async def run_afasa_sla_watchdog(
    *,
    security_port: ISecurityPort,
    enterprise_tools: IEnterpriseToolsPort,
    event_bus: IEventBus,
    now: datetime | None = None,
    warning_window_hours: float = 2.0,
) -> dict[str, int]:
    """Check open FRAUD_BSF emails near/past SLA deadline and emit idempotent alerts."""
    ref_now = now or datetime.now(UTC)
    emails = await security_port.list_inbound_emails(mailbox="FRAUD_BSF", limit=200)
    existing_msgs = await enterprise_tools.list_teams_messages(
        channel_name="fraud-ops", limit=200
    )
    seen_keys = {
        str(m.metadata_json["dedupe_key"])
        for m in existing_msgs
        if isinstance(m.metadata_json, dict) and m.metadata_json.get("dedupe_key")
    }

    alerts_created = 0
    skipped_existing = 0
    closed_statuses = {"CLOSED", "RESOLVED", "ARCHIVED", "QUARANTINED"}

    for email in emails:
        if email.quarantined or email.status.upper() in closed_statuses:
            continue

        deadline = email.sla_deadline_at or (email.received_at + timedelta(hours=4))
        if ref_now < deadline - timedelta(hours=warning_window_hours):
            continue

        breached = ref_now >= deadline
        sla_status = "BREACHED" if breached else "WARNING_2H"
        dedupe_key = f"afasa-sla:{email.message_id}:{sla_status}"
        if dedupe_key in seen_keys:
            skipped_existing += 1
            continue

        remaining_minutes = int((deadline - ref_now).total_seconds() // 60)
        severity = "CRITICAL" if breached else "WARNING"
        status_label = "SLA BREACHED" if breached else "SLA WARNING (<2h)"
        subject = f"[{status_label}] AFASA 4-hr Notice: {email.subject[:120]}"
        body = (
            f"Inbound FRAUD_BSF message {email.message_id} from {email.sender} "
            f"has deadline {deadline.isoformat()} (delta {remaining_minutes}m)."
        )
        metadata = {
            "dedupe_key": dedupe_key,
            "message_id": email.message_id,
            "sla_status": sla_status,
            "sla_deadline_at": deadline.isoformat(),
            "remaining_minutes": remaining_minutes,
        }

        await enterprise_tools.post_teams_message(
            channel_name="fraud-ops",
            sender="AFASA SLA Watchdog",
            subject=subject,
            body=body,
            severity=severity,
            metadata_json=metadata,
        )
        seen_keys.add(dedupe_key)
        alerts_created += 1

        sec_event_type = "AFASA_SLA_BREACHED" if breached else "AFASA_SLA_WARNING"
        await event_bus.publish(
            STREAM_SEC_EVENTS,
            DomainEvent(
                stream=STREAM_SEC_EVENTS,
                event_type=sec_event_type,
                correlation_id=email.message_id,
                payload={
                    "severity": severity,
                    "source": "afasa-sla-watchdog",
                    "target_ref": email.message_id,
                    "sla_status": sla_status,
                    "sla_deadline_at": deadline.isoformat(),
                    "remaining_minutes": remaining_minutes,
                },
            ),
        )
        await event_bus.publish(
            STREAM_AUDIT_EVENTS,
            DomainEvent(
                stream=STREAM_AUDIT_EVENTS,
                event_type="AFASA_SLA_ALERT",
                correlation_id=email.message_id,
                payload={
                    "event_type": "AFASA_SLA_ALERT",
                    "actor": "afasa-sla-watchdog",
                    "subject_ref": email.message_id,
                    "policy_name": "AFASA 4-Hour Notice SLA",
                    "outcome": "ALERTED",
                    "details": metadata,
                    "correlation_id": email.message_id,
                },
            ),
        )

    return {
        "checked": len(emails),
        "alerts_created": alerts_created,
        "skipped_existing": skipped_existing,
    }


async def run_consume_audit_stream(
    *,
    event_bus: IEventBus,
    audit_repo: IAuditRepository,
    consumer_name: str = "audit-sink-1",
    batch_size: int = 50,
    block_ms: int = 50,
) -> dict[str, int]:
    """Consume nexus.audit.events via cg-audit-sink, persist to audit_events, and ack."""
    envelopes = await event_bus.consume(
        STREAM_AUDIT_EVENTS,
        group=AUDIT_SINK_GROUP,
        consumer=consumer_name,
        count=batch_size,
        block_ms=block_ms,
    )
    persisted = 0
    failed = 0

    for env in envelopes:
        payload = env.event.payload
        event_type = str(payload.get("event_type") or env.event.event_type)
        actor = str(payload.get("actor") or "system")
        subject_ref = str(payload.get("subject_ref") or env.stream)
        outcome = str(payload.get("outcome") or "RECORDED")
        policy_raw = payload.get("policy_name")
        policy_name = str(policy_raw) if policy_raw is not None else None
        raw_details = payload.get("details")
        details = raw_details if isinstance(raw_details, dict) else dict(payload)
        correlation_id = str(payload.get("correlation_id") or env.event.correlation_id)

        try:
            await audit_repo.append_event(
                event_type=event_type,
                actor=actor,
                subject_ref=subject_ref,
                outcome=outcome,
                policy_name=policy_name,
                details=details,
                correlation_id=correlation_id,
            )
            await event_bus.ack(STREAM_AUDIT_EVENTS, AUDIT_SINK_GROUP, env.message_id)
            persisted += 1
        except Exception:
            logger.exception("Failed to persist audit stream message %s", env.message_id)
            failed += 1

    return {
        "consumed": len(envelopes),
        "persisted": persisted,
        "failed": failed,
    }


async def _poll_mailpit_job() -> dict[str, int]:
    async with get_session_factory()() as session:
        return await run_poll_mailpit_to_stream(
            mailbox_port=get_mailbox_port(),
            security_port=PostgresSecurityRepository(session),
            event_bus=get_event_bus(),
        )


async def _afasa_sla_job() -> dict[str, int]:
    async with get_session_factory()() as session:
        return await run_afasa_sla_watchdog(
            security_port=PostgresSecurityRepository(session),
            enterprise_tools=PostgresEnterpriseToolsRepository(session),
            event_bus=get_event_bus(),
        )


async def _consume_audit_job() -> dict[str, int]:
    async with get_session_factory()() as session:
        return await run_consume_audit_stream(
            event_bus=get_event_bus(),
            audit_repo=PostgresAuditRepository(session),
        )


@celery_app.task(name="mock_bank.poll_mailpit_to_stream")
def poll_mailpit_to_stream() -> dict[str, int]:
    """Celery task wrapper for polling Mailpit into bank.mail.inbound."""
    return asyncio.run(_poll_mailpit_job())


@celery_app.task(name="mock_bank.afasa_sla_watchdog")
def afasa_sla_watchdog() -> dict[str, int]:
    """Celery task wrapper for the AFASA 4-hour SLA watchdog."""
    return asyncio.run(_afasa_sla_job())


@celery_app.task(name="mock_bank.consume_audit_stream")
def consume_audit_stream() -> dict[str, int]:
    """Celery task wrapper for persisting nexus.audit.events into PostgreSQL."""
    return asyncio.run(_consume_audit_job())
