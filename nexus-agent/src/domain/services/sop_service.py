from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from core.entities.governance import SopRecord, SopStatus
from core.interfaces.governance.i_sop_and_learning import ISopLifecycleService, ISopRepository


class SopLifecycleService(ISopLifecycleService):
    """Maker-Checker SOP lifecycle service enforcing fixture gating and reviewer != author."""

    def __init__(self, *, repo: ISopRepository) -> None:
        self._repo = repo

    async def create_draft(
        self,
        *,
        sop_code: str,
        title: str,
        agent_name: str,
        content_md: str,
        author_id: str,
        version: int = 1,
    ) -> SopRecord:
        code = sop_code.strip()
        clean_title = title.strip()
        clean_agent = agent_name.strip()
        clean_content = content_md.strip()
        clean_author = author_id.strip()
        if not all((code, clean_title, clean_agent, clean_content, clean_author)):
            raise ValueError(
                "sop_code, title, agent_name, content_md, and author_id are required."
            )

        existing = await self._repo.get_by_code(code)
        if existing is not None:
            raise ValueError(f"SOP with sop_code '{code}' already exists.")

        now = datetime.now(UTC)
        sop = SopRecord(
            sop_code=code,
            title=clean_title,
            agent_name=clean_agent,
            version=version,
            content_md=clean_content,
            status="DRAFT",
            author_id=clean_author,
            is_active=False,
            created_at=now,
            updated_at=now,
        )
        return await self._repo.create(sop)

    async def record_fixture_results(
        self,
        *,
        sop_id: UUID,
        passed: bool,
        results: dict[str, Any] | None = None,
    ) -> SopRecord:
        sop = await self._repo.get_by_id(sop_id)
        if sop is None:
            raise LookupError(f"SOP '{sop_id}' not found.")
        if sop.status not in ("DRAFT", "CHANGES_NEEDED"):
            raise ValueError(
                f"Cannot record fixture results when SOP status is '{sop.status}'."
            )
        updated = sop.model_copy(
            update={
                "fixture_passed": passed,
                "fixture_results": dict(results or {}),
                "updated_at": datetime.now(UTC),
            }
        )
        return await self._repo.update(updated)

    async def submit_for_review(self, *, sop_id: UUID, actor: str) -> SopRecord:
        if not actor.strip():
            raise ValueError("actor is required to submit an SOP for review.")
        sop = await self._repo.get_by_id(sop_id)
        if sop is None:
            raise LookupError(f"SOP '{sop_id}' not found.")
        if sop.status not in ("DRAFT", "CHANGES_NEEDED"):
            raise ValueError(
                f"Only DRAFT or CHANGES_NEEDED SOPs can be submitted (got '{sop.status}')."
            )
        if sop.fixture_passed is not True:
            raise ValueError(
                "Cannot submit SOP for review: fixture verification has not passed."
            )

        updated = sop.model_copy(
            update={
                "status": "IN_REVIEW",
                "reviewer_id": None,
                "review_comment": None,
                "updated_at": datetime.now(UTC),
            }
        )
        return await self._repo.update(updated)

    async def review_sop(
        self,
        *,
        sop_id: UUID,
        reviewer_id: str,
        approve: bool,
        comment: str = "",
    ) -> SopRecord:
        clean_reviewer = reviewer_id.strip()
        if not clean_reviewer:
            raise ValueError("reviewer_id is required.")
        sop = await self._repo.get_by_id(sop_id)
        if sop is None:
            raise LookupError(f"SOP '{sop_id}' not found.")
        if clean_reviewer.lower() == sop.author_id.strip().lower():
            raise PermissionError(
                "Maker-checker violation: reviewer cannot be the same user as the SOP author."
            )
        if sop.status != "IN_REVIEW":
            raise ValueError(
                f"Only IN_REVIEW SOPs can be reviewed (got '{sop.status}')."
            )

        next_status: SopStatus = "PUBLISHED" if approve else "CHANGES_NEEDED"
        updated = sop.model_copy(
            update={
                "status": next_status,
                "is_active": approve,
                "reviewer_id": clean_reviewer,
                "review_comment": comment.strip() or None,
                "updated_at": datetime.now(UTC),
            }
        )
        return await self._repo.update(updated)

    async def suspend_sop(
        self,
        *,
        sop_id: UUID,
        actor: str,
        reason: str = "",
    ) -> SopRecord:
        if not actor.strip():
            raise ValueError("actor is required to suspend an SOP.")
        sop = await self._repo.get_by_id(sop_id)
        if sop is None:
            raise LookupError(f"SOP '{sop_id}' not found.")
        updated = sop.model_copy(
            update={
                "status": "SUSPENDED",
                "is_active": False,
                "review_comment": reason.strip() or sop.review_comment,
                "updated_at": datetime.now(UTC),
            }
        )
        return await self._repo.update(updated)

    async def list_sops(
        self,
        *,
        agent_name: str | None = None,
        status: str | None = None,
    ) -> list[SopRecord]:
        return await self._repo.list_sops(agent_name=agent_name, status=status)
