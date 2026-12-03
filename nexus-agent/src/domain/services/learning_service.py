import re
from decimal import Decimal
from uuid import UUID

from core.entities.governance import LearningRecord, LearningStatus
from core.interfaces.governance.i_sop_and_learning import (
    ILearningRepository,
    ILearningService,
)

_EMAIL_RE = re.compile(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")
_CARD16_RE = re.compile(r"(?<![0-9a-fA-F-])\d{4}-\d{4}-\d{4}-\d{4}(?![0-9a-fA-F-])")
_PHILSYS_RE = re.compile(
    r"(?<![0-9a-fA-F-])(?:PSN-)?\d{4}[-\s]\d{4}[-\s]\d{4}(?![0-9a-fA-F-])"
)
_TIN_RE = re.compile(
    r"(?<![0-9a-fA-F-])\d{3}-\d{3}-\d{3}(?:-\d{3})?(?![0-9a-fA-F-])"
)
_SSS_RE = re.compile(r"(?<![0-9a-fA-F-])\d{2}-\d{7}-\d(?![0-9a-fA-F-])")
_MOBILE_PH_RE = re.compile(
    r"(?<![0-9a-fA-F-])(?:\+63[\s-]?9\d{2}[\s-]?\d{3}[\s-]?\d{4}|09\d{2}[\s-]?\d{3}[\s-]?\d{4})(?![0-9a-fA-F-])"
)
_LONG_ACCT_RE = re.compile(r"(?<![0-9a-fA-F-])\d{10,16}(?![0-9a-fA-F-])")


def detect_unmasked_pii(text: str) -> list[str]:
    """Return names of any unmasked RA 10173 / Philippine PII patterns detected in text."""
    if not text:
        return []

    findings: list[str] = []
    for match in _EMAIL_RE.finditer(text):
        local_part = match.group(1)
        if "*" not in local_part:
            findings.append("email")
            break

    checks = (
        ("card_number", _CARD16_RE),
        ("philsys_id", _PHILSYS_RE),
        ("tin", _TIN_RE),
        ("sss", _SSS_RE),
        ("ph_mobile", _MOBILE_PH_RE),
        ("account_number", _LONG_ACCT_RE),
    )
    for label, pattern in checks:
        if pattern.search(text):
            findings.append(label)

    return findings


class LearningService(ILearningService):
    """Scoped personal & PII-checked Maker-Checker global learning service."""

    def __init__(self, *, repo: ILearningRepository) -> None:
        self._repo = repo

    async def add_personal_learning(
        self,
        *,
        user_id: str,
        agent_name: str,
        subject_ref: str,
        category: str,
        summary: str,
        confidence: Decimal = Decimal("0.8000"),
        source_run_id: UUID | None = None,
    ) -> LearningRecord:
        clean_user = user_id.strip()
        if not clean_user or not agent_name.strip() or not summary.strip():
            raise ValueError("user_id, agent_name, and summary are required.")
        record = LearningRecord(
            agent_name=agent_name.strip(),
            subject_ref=subject_ref.strip() or "general",
            category=category.strip() or "operator_note",
            summary=summary.strip(),
            confidence=confidence,
            scope="PERSONAL",
            user_id=clean_user,
            status="PRIVATE",
            source_run_id=source_run_id,
        )
        return await self._repo.create(record)

    async def list_personal_learnings(
        self,
        *,
        user_id: str,
        agent_name: str | None = None,
    ) -> list[LearningRecord]:
        clean_user = user_id.strip()
        if not clean_user:
            raise ValueError("user_id is required.")
        return await self._repo.list_personal(user_id=clean_user, agent_name=agent_name)

    async def propose_global_learning(
        self,
        *,
        proposer_id: str,
        agent_name: str,
        subject_ref: str,
        category: str,
        summary: str,
        confidence: Decimal = Decimal("0.8000"),
        source_run_id: UUID | None = None,
    ) -> LearningRecord:
        clean_proposer = proposer_id.strip()
        if not clean_proposer or not agent_name.strip() or not summary.strip():
            raise ValueError("proposer_id, agent_name, and summary are required.")

        pii_hits = detect_unmasked_pii(f"{subject_ref}\n{category}\n{summary}")
        if pii_hits:
            joined = ", ".join(pii_hits)
            raise ValueError(
                f"Global learning rejected: unmasked Philippine PII detected ({joined})."
            )

        record = LearningRecord(
            agent_name=agent_name.strip(),
            subject_ref=subject_ref.strip() or "general",
            category=category.strip() or "operational_pattern",
            summary=summary.strip(),
            confidence=confidence,
            scope="GLOBAL",
            user_id=clean_proposer,
            status="PENDING_REVIEW",
            source_run_id=source_run_id,
        )
        return await self._repo.create(record)

    async def review_global_learning(
        self,
        *,
        learning_id: UUID,
        reviewer_id: str,
        approve: bool,
        comment: str = "",
    ) -> LearningRecord:
        clean_reviewer = reviewer_id.strip()
        if not clean_reviewer:
            raise ValueError("reviewer_id is required.")
        record = await self._repo.get_by_id(learning_id)
        if record is None:
            raise LookupError(f"Learning '{learning_id}' not found.")
        if record.scope != "GLOBAL":
            raise ValueError("Only GLOBAL learning proposals can be reviewed.")
        if record.status != "PENDING_REVIEW":
            raise ValueError(
                f"Only PENDING_REVIEW global learnings can be reviewed (got '{record.status}')."
            )
        if clean_reviewer.lower() == record.user_id.strip().lower():
            raise PermissionError(
                "Maker-checker violation: reviewer cannot be the learning proposer."
            )

        next_status: LearningStatus = "APPROVED" if approve else "REJECTED"
        updated = record.model_copy(
            update={
                "status": next_status,
                "reviewer_id": clean_reviewer,
                "review_comment": comment.strip() or None,
            }
        )
        return await self._repo.update(updated)

    async def list_global_learnings(
        self,
        *,
        agent_name: str | None = None,
        status: str | None = None,
    ) -> list[LearningRecord]:
        return await self._repo.list_global(agent_name=agent_name, status=status)
