from decimal import Decimal

import pytest

from domain.services.learning_service import LearningService, detect_unmasked_pii
from domain.services.sop_service import SopLifecycleService
from infrastructure.postgresql.repositories.sop_learning_repo import (
    InMemoryLearningRepository,
    InMemorySopRepository,
)


async def test_sop_lifecycle_requires_passing_fixtures_and_enforces_maker_checker() -> None:
    svc = SopLifecycleService(repo=InMemorySopRepository())

    draft = await svc.create_draft(
        sop_code="SOP-FRAUD-002",
        title="AFASA Hold Escalation v2",
        agent_name="frank",
        content_md="# Step 1\nVerify baseline before WATCHLIST.",
        author_id="alice.maker",
    )
    assert draft.status == "DRAFT"
    assert draft.is_active is False

    # Submitting before running fixtures must fail
    with pytest.raises(ValueError, match="fixture verification"):
        await svc.submit_for_review(sop_id=draft.id, actor="alice.maker")

    # Recording failed fixtures still blocks submission
    failed = await svc.record_fixture_results(
        sop_id=draft.id,
        passed=False,
        results={"cases_passed": 2, "cases_failed": 1},
    )
    assert failed.fixture_passed is False
    with pytest.raises(ValueError, match="fixture verification"):
        await svc.submit_for_review(sop_id=draft.id, actor="alice.maker")

    # Passing fixtures enables submission
    passed = await svc.record_fixture_results(
        sop_id=draft.id,
        passed=True,
        results={"cases_passed": 3, "cases_failed": 0},
    )
    assert passed.fixture_passed is True
    in_review = await svc.submit_for_review(sop_id=draft.id, actor="alice.maker")
    assert in_review.status == "IN_REVIEW"

    # Maker == Checker must raise PermissionError (maps to HTTP 403)
    with pytest.raises(PermissionError, match="Maker-checker"):
        await svc.review_sop(
            sop_id=draft.id,
            reviewer_id="ALICE.MAKER",
            approve=True,
            comment="Self-approving",
        )

    # Distinct reviewer requesting changes -> CHANGES_NEEDED
    changes = await svc.review_sop(
        sop_id=draft.id,
        reviewer_id="bob.checker",
        approve=False,
        comment="Clarify 4-hour SLA step.",
    )
    assert changes.status == "CHANGES_NEEDED"
    assert changes.is_active is False

    # Re-test fixtures, resubmit, and publish by distinct reviewer
    await svc.record_fixture_results(sop_id=draft.id, passed=True, results={"cases_passed": 4})
    await svc.submit_for_review(sop_id=draft.id, actor="alice.maker")
    published = await svc.review_sop(
        sop_id=draft.id,
        reviewer_id="bob.checker",
        approve=True,
        comment="LGTM",
    )
    assert published.status == "PUBLISHED"
    assert published.is_active is True
    assert published.reviewer_id == "bob.checker"

    suspended = await svc.suspend_sop(
        sop_id=draft.id,
        actor="bob.checker",
        reason="Superseded by v3",
    )
    assert suspended.status == "SUSPENDED"
    assert suspended.is_active is False


async def test_learning_service_personal_isolation_and_global_pii_and_maker_checker() -> None:
    svc = LearningService(repo=InMemoryLearningRepository())

    await svc.add_personal_learning(
        user_id="alice",
        agent_name="louis",
        subject_ref="LOAN-100",
        category="checklist",
        summary="Verify ITR signature before queuing LOAN_DECISION.",
    )
    await svc.add_personal_learning(
        user_id="bob",
        agent_name="louis",
        subject_ref="LOAN-200",
        category="checklist",
        summary="Bob private note.",
    )

    alice_notes = await svc.list_personal_learnings(user_id="alice")
    bob_notes = await svc.list_personal_learnings(user_id="bob")
    assert len(alice_notes) == 1
    assert alice_notes[0].summary.startswith("Verify ITR")
    assert len(bob_notes) == 1
    assert bob_notes[0].summary == "Bob private note."

    # Unmasked Philippine PII must be rejected on global learning proposals
    for pii_text in (
        "Borrower email juan.delacruz@uno.ph prefers morning calls.",
        "Contact mobile +63 917 555 1234 for verification.",
        "Customer mobile 09175551234 flagged.",
        "TIN 123-456-789-000 verified against BIR.",
        "SSS 34-1234567-8 matched employer record.",
        "PhilSys PSN-1234-5678-9012 checked.",
        "Account 109876543210 had payroll spike.",
    ):
        assert detect_unmasked_pii(pii_text)
        with pytest.raises(ValueError, match="unmasked Philippine PII"):
            await svc.propose_global_learning(
                proposer_id="alice",
                agent_name="frank",
                subject_ref="PAYROLL",
                category="false_positive",
                summary=pii_text,
            )

    # Masked text is accepted into PENDING_REVIEW
    proposal = await svc.propose_global_learning(
        proposer_id="alice",
        agent_name="frank",
        subject_ref="PAYROLL-15",
        category="false_positive",
        summary="Inbound credit on day 15 from j***@uno.ph / 09*******1234 is benign payroll.",
        confidence=Decimal("0.9100"),
    )
    assert proposal.scope == "GLOBAL"
    assert proposal.status == "PENDING_REVIEW"

    # Maker == Checker rejected
    with pytest.raises(PermissionError, match="Maker-checker"):
        await svc.review_global_learning(
            learning_id=proposal.id,
            reviewer_id="alice",
            approve=True,
        )

    # Distinct Checker approves
    approved = await svc.review_global_learning(
        learning_id=proposal.id,
        reviewer_id="risk-lead-1",
        approve=True,
        comment="Verified across 30 days.",
    )
    assert approved.status == "APPROVED"
    assert approved.reviewer_id == "risk-lead-1"
