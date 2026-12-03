from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import uuid4

from core.entities.governance import ApprovalItem, AuditEvent
from core.interfaces.governance.i_governance import IApprovalRepository
from domain.services.hash_chain import (
    GENESIS_HASH,
    build_audit_payload,
    compute_chain_hash,
    compute_payload_hash,
    verify_audit_chain,
)
from domain.services.pii_masker import PiiMasker
from domain.services.policy_gate import PolicyGate


class _StubApprovalRepo(IApprovalRepository):
    def __init__(self, items: list[ApprovalItem]) -> None:
        self._items = items

    async def list_approvals(
        self, *, status: str | None = None, limit: int = 50
    ) -> list[ApprovalItem]:
        del status, limit
        return list(self._items)

    async def get_by_code(self, approval_code: str) -> ApprovalItem | None:
        return next((i for i in self._items if i.approval_code == approval_code), None)

    async def get_approved_for_target(
        self,
        *,
        action_types: set[str],
        target_ref: str,
        approval_code: str | None = None,
    ) -> ApprovalItem | None:
        for item in self._items:
            if item.action_type not in action_types:
                continue
            if item.target_ref != target_ref or item.status != "APPROVED":
                continue
            if approval_code and item.approval_code != approval_code:
                continue
            return item
        return None

    async def create_approval(self, item: ApprovalItem) -> ApprovalItem:
        self._items.append(item)
        return item

    async def decide_approval(
        self,
        *,
        approval_code: str,
        decision: str,
        decided_by: str,
        decision_notes: str | None = None,
    ) -> ApprovalItem:
        raise NotImplementedError


def test_pii_masker_masks_ph_identifiers_in_strings_and_nested_structures() -> None:
    masker = PiiMasker()
    raw_text = (
        "Client Juan Dela Cruz (juan.delacruz@unobank-demo.ph), "
        "PhilSys PSN-1234-5678-9012, TIN 123-456-789-001, SSS 34-1234567-8, "
        "mobiles +639171234567 and 0917-888-9999, acct 109283746512."
    )
    masked = masker.mask_text(raw_text)
    assert "juan.delacruz@" not in masked
    assert "j***@unobank-demo.ph" in masked
    assert "1234-5678-9012" not in masked
    assert "PSN-****-****-9012" in masked
    assert "123-456-789-001" not in masked
    assert "***-***-***-001" in masked
    assert "34-1234567-8" not in masked
    assert "**-*******-8" in masked
    assert "+639171234567" not in masked
    assert "+63*******4567" in masked
    assert "0917-888-9999" not in masked
    assert "09*******9999" in masked
    assert "109283746512" not in masked
    assert "********6512" in masked

    # Synthetic account ref and UUID must stay intact
    uid = "8b7f4c9a-3e2d-4d62-9f4a-123456789012"
    payload = {
        "id": uid,
        "account_number": "ACC-0001-4471",
        "contacts": [{"email": "maria@example.ph", "phone": "09181112222"}],
    }
    masked_payload = masker.mask_payload(payload)
    assert masked_payload["id"] == uid
    assert masked_payload["account_number"] == "ACC-0001-4471"
    assert masked_payload["contacts"][0]["email"] == "m***@example.ph"
    assert masked_payload["contacts"][0]["phone"] == "09*******2222"


async def test_policy_gate_autonomous_vs_hitl_and_maker_checker() -> None:
    now = datetime.now(UTC)
    pending_item = ApprovalItem(
        id=uuid4(),
        approval_code="APR-PEND",
        action_type="FREEZE_ACCOUNT",
        policy_name="Human Approval for Account Freezes",
        requester="Francis (Agent)",
        target_ref="ACC-0001-4471",
        amount=Decimal("1240000.00"),
        reason="Suspected mule fan-out",
        status="PENDING",
        created_at=now,
    )
    same_maker_item = ApprovalItem(
        id=uuid4(),
        approval_code="APR-SAME",
        action_type="LOAN_DECISION",
        policy_name="Human Approval for Loan Decisions",
        requester="loan.officer@unobank-demo.ph",
        target_ref="LN-1001",
        reason="Approve loan",
        status="APPROVED",
        decided_by="loan.officer@unobank-demo.ph",
        created_at=now,
        decided_at=now,
    )
    valid_item = ApprovalItem(
        id=uuid4(),
        approval_code="APR-OK",
        action_type="FREEZE_ACCOUNT",
        policy_name="Human Approval for Account Freezes",
        requester="Francis (Agent)",
        target_ref="ACC-0001-4471",
        reason="Confirmed AFASA hold",
        status="APPROVED",
        decided_by="risk.lead@unobank-demo.ph",
        created_at=now,
        decided_at=now,
    )

    # Without approved record: autonomous passes, HITL fails
    gate_unapproved = PolicyGate(_StubApprovalRepo([pending_item, same_maker_item]))
    auto = await gate_unapproved.evaluate(
        action_type="WATCHLIST", target_ref="ACC-0001-4471", actor="Francis (Agent)"
    )
    assert auto.allowed is True
    assert auto.mode == "AUTONOMOUS"

    for hitl_action in ("AFASA_HOLD_30D", "freeze_account", "SEC_PR_MERGE", "BSP_FILING"):
        denied = await gate_unapproved.evaluate(
            action_type=hitl_action, target_ref="ACC-0001-4471", actor="Francis (Agent)"
        )
        assert denied.allowed is False
        assert denied.mode == "HITL_REQUIRED"

    # Maker == Checker rejected
    maker_checker_denied = await gate_unapproved.evaluate(
        action_type="LOAN_DECISION", target_ref="LN-1001", actor="agent"
    )
    assert maker_checker_denied.allowed is False
    assert "Maker-checker" in maker_checker_denied.reason

    # Distinct checker approved -> allowed
    gate_approved = PolicyGate(_StubApprovalRepo([valid_item]))
    allowed = await gate_approved.evaluate(
        action_type="AFASA_HOLD_30D",
        target_ref="ACC-0001-4471",
        actor="Francis (Agent)",
        approval_code="APR-OK",
    )
    assert allowed.allowed is True
    assert allowed.approval_code == "APR-OK"


def _make_chained_events(count: int = 3) -> list[AuditEvent]:
    events: list[AuditEvent] = []
    prev_hash = GENESIS_HASH
    base_time = datetime(2026, 12, 2, 8, 0, 0, tzinfo=UTC)
    for idx in range(count):
        ts = base_time + timedelta(seconds=idx)
        details = {"step": idx}
        payload_hash = compute_payload_hash(
            build_audit_payload(
                event_type="TEST_EVENT",
                actor="tester",
                subject_ref=f"ACC-{idx}",
                policy_name="Autonomous",
                outcome="ALLOWED",
                details=details,
                correlation_id=f"corr-{idx}",
                created_at=ts,
            )
        )
        event = AuditEvent(
            id=uuid4(),
            event_type="TEST_EVENT",
            actor="tester",
            subject_ref=f"ACC-{idx}",
            policy_name="Autonomous",
            outcome="ALLOWED",
            details=details,
            correlation_id=f"corr-{idx}",
            payload_hash=payload_hash,
            prev_hash=prev_hash,
            created_at=ts,
        )
        events.append(event)
        prev_hash = compute_chain_hash(event.prev_hash, event.payload_hash)
    return events


def test_hash_chain_verification_and_tamper_detection() -> None:
    events = _make_chained_events(3)
    ok = verify_audit_chain(events)
    assert ok.valid is True
    assert ok.total_events == 3

    # Tamper payload details on middle event
    tampered_payload = list(events)
    tampered_payload[1] = events[1].model_copy(update={"details": {"step": 999}})
    res1 = verify_audit_chain(tampered_payload)
    assert res1.valid is False
    assert res1.broken_event_id == str(events[1].id)

    # Tamper prev_hash linkage on last event
    tampered_link = list(events)
    tampered_link[2] = events[2].model_copy(update={"prev_hash": "f" * 64})
    res2 = verify_audit_chain(tampered_link)
    assert res2.valid is False
    assert res2.broken_event_id == str(events[2].id)
