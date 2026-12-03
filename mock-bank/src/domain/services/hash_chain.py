import hashlib
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

from core.entities.governance import AuditChainVerification, AuditEvent

GENESIS_HASH = "0" * 64


def build_audit_payload(
    *,
    event_type: str,
    actor: str,
    subject_ref: str,
    policy_name: str | None,
    outcome: str,
    details: dict[str, Any],
    correlation_id: str,
    created_at: datetime,
) -> dict[str, Any]:
    """Build the canonical dictionary hashed into an audit event's payload_hash."""
    ts = created_at.replace(tzinfo=UTC) if created_at.tzinfo is None else created_at.astimezone(UTC)
    return {
        "event_type": event_type,
        "actor": actor,
        "subject_ref": subject_ref,
        "policy_name": policy_name,
        "outcome": outcome,
        "details": details,
        "correlation_id": correlation_id,
        "created_at": ts.isoformat(),
    }


def compute_payload_hash(payload: dict[str, Any]) -> str:
    """Compute a deterministic SHA-256 digest of a canonical JSON payload."""
    canonical = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_chain_hash(prev_hash: str, payload_hash: str) -> str:
    """Link previous chain hash and current payload hash using SHA-256."""
    material = f"{prev_hash}:{payload_hash}".encode()
    return hashlib.sha256(material).hexdigest()


def verify_audit_chain(events: Sequence[AuditEvent]) -> AuditChainVerification:
    """Verify hash linkage and payload integrity across chronological audit events."""
    expected_prev_hash = GENESIS_HASH
    for idx, event in enumerate(events):
        if event.prev_hash != expected_prev_hash:
            return AuditChainVerification(
                valid=False,
                total_events=len(events),
                broken_event_id=str(event.id),
                reason=(
                    f"Chain linkage mismatch at index {idx}: "
                    f"expected prev_hash={expected_prev_hash}, got={event.prev_hash}"
                ),
            )

        expected_payload_hash = compute_payload_hash(
            build_audit_payload(
                event_type=event.event_type,
                actor=event.actor,
                subject_ref=event.subject_ref,
                policy_name=event.policy_name,
                outcome=event.outcome,
                details=event.details,
                correlation_id=event.correlation_id,
                created_at=event.created_at,
            )
        )
        if event.payload_hash != expected_payload_hash:
            return AuditChainVerification(
                valid=False,
                total_events=len(events),
                broken_event_id=str(event.id),
                reason=f"Payload hash mismatch at index {idx} (event {event.id}).",
            )

        expected_prev_hash = compute_chain_hash(event.prev_hash, event.payload_hash)

    return AuditChainVerification(valid=True, total_events=len(events))
