from typing import cast
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.entities.governance import (
    LearningRecord,
    LearningScope,
    LearningStatus,
    SopRecord,
    SopStatus,
)
from core.interfaces.governance.i_sop_and_learning import ILearningRepository, ISopRepository
from infrastructure.postgresql.models.nexus_core import NexusLearningModel, NexusSopModel


def _model_to_sop(row: NexusSopModel) -> SopRecord:
    return SopRecord(
        id=row.id,
        sop_code=row.sop_code,
        title=row.title,
        agent_name=row.agent_name,
        version=row.version,
        content_md=row.content_md,
        status=cast(SopStatus, row.status),
        author_id=row.author_id,
        reviewer_id=row.reviewer_id,
        review_comment=row.review_comment,
        fixture_passed=row.fixture_passed,
        fixture_results=dict(row.fixture_results or {}),
        is_active=row.is_active,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _model_to_learning(row: NexusLearningModel) -> LearningRecord:
    return LearningRecord(
        id=row.id,
        agent_name=row.agent_name,
        subject_ref=row.subject_ref,
        category=row.category,
        summary=row.summary,
        confidence=row.confidence,
        scope=cast(LearningScope, row.scope),
        user_id=row.user_id,
        status=cast(LearningStatus, row.status),
        reviewer_id=row.reviewer_id,
        review_comment=row.review_comment,
        source_run_id=row.source_run_id,
        created_at=row.created_at,
    )


class InMemorySopRepository(ISopRepository):
    """In-memory SOP repository for tests and local dev without Postgres."""

    def __init__(self) -> None:
        self._items: dict[UUID, SopRecord] = {}

    async def create(self, sop: SopRecord) -> SopRecord:
        self._items[sop.id] = sop
        return sop

    async def get_by_id(self, sop_id: UUID) -> SopRecord | None:
        return self._items.get(sop_id)

    async def get_by_code(self, sop_code: str) -> SopRecord | None:
        for sop in self._items.values():
            if sop.sop_code == sop_code:
                return sop
        return None

    async def update(self, sop: SopRecord) -> SopRecord:
        self._items[sop.id] = sop
        return sop

    async def list_sops(
        self,
        *,
        agent_name: str | None = None,
        status: str | None = None,
    ) -> list[SopRecord]:
        return [
            sop
            for sop in self._items.values()
            if (agent_name is None or sop.agent_name == agent_name)
            and (status is None or sop.status == status)
        ]


class InMemoryLearningRepository(ILearningRepository):
    """In-memory Learning repository for tests and local dev without Postgres."""

    def __init__(self) -> None:
        self._items: dict[UUID, LearningRecord] = {}

    async def create(self, learning: LearningRecord) -> LearningRecord:
        self._items[learning.id] = learning
        return learning

    async def get_by_id(self, learning_id: UUID) -> LearningRecord | None:
        return self._items.get(learning_id)

    async def update(self, learning: LearningRecord) -> LearningRecord:
        self._items[learning.id] = learning
        return learning

    async def list_personal(
        self,
        *,
        user_id: str,
        agent_name: str | None = None,
    ) -> list[LearningRecord]:
        return [
            item
            for item in self._items.values()
            if item.scope == "PERSONAL"
            and item.user_id == user_id
            and (agent_name is None or item.agent_name == agent_name)
        ]

    async def list_global(
        self,
        *,
        agent_name: str | None = None,
        status: str | None = None,
    ) -> list[LearningRecord]:
        return [
            item
            for item in self._items.values()
            if item.scope == "GLOBAL"
            and (agent_name is None or item.agent_name == agent_name)
            and (status is None or item.status == status)
        ]


class PostgresSopRepository(ISopRepository):
    """Async SQLAlchemy repository backed by nexus_core.nexus_sops."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def create(self, sop: SopRecord) -> SopRecord:
        async with self._session_factory() as session:
            row = NexusSopModel(
                id=sop.id,
                sop_code=sop.sop_code,
                title=sop.title,
                agent_name=sop.agent_name,
                version=sop.version,
                content_md=sop.content_md,
                status=sop.status,
                author_id=sop.author_id,
                reviewer_id=sop.reviewer_id,
                review_comment=sop.review_comment,
                fixture_passed=sop.fixture_passed,
                fixture_results=sop.fixture_results,
                is_active=sop.is_active,
                created_at=sop.created_at,
                updated_at=sop.updated_at,
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return _model_to_sop(row)

    async def get_by_id(self, sop_id: UUID) -> SopRecord | None:
        async with self._session_factory() as session:
            row = await session.get(NexusSopModel, sop_id)
            return _model_to_sop(row) if row is not None else None

    async def get_by_code(self, sop_code: str) -> SopRecord | None:
        async with self._session_factory() as session:
            stmt = select(NexusSopModel).where(NexusSopModel.sop_code == sop_code)
            row = (await session.execute(stmt)).scalar_one_or_none()
            return _model_to_sop(row) if row is not None else None

    async def update(self, sop: SopRecord) -> SopRecord:
        async with self._session_factory() as session:
            row = await session.get(NexusSopModel, sop.id)
            if row is None:
                raise LookupError(f"SOP '{sop.id}' not found.")
            row.title = sop.title
            row.content_md = sop.content_md
            row.version = sop.version
            row.status = sop.status
            row.reviewer_id = sop.reviewer_id
            row.review_comment = sop.review_comment
            row.fixture_passed = sop.fixture_passed
            row.fixture_results = sop.fixture_results
            row.is_active = sop.is_active
            row.updated_at = sop.updated_at
            await session.commit()
            await session.refresh(row)
            return _model_to_sop(row)

    async def list_sops(
        self,
        *,
        agent_name: str | None = None,
        status: str | None = None,
    ) -> list[SopRecord]:
        async with self._session_factory() as session:
            stmt = select(NexusSopModel).order_by(NexusSopModel.created_at.desc())
            if agent_name is not None:
                stmt = stmt.where(NexusSopModel.agent_name == agent_name)
            if status is not None:
                stmt = stmt.where(NexusSopModel.status == status)
            rows = (await session.execute(stmt)).scalars().all()
            return [_model_to_sop(row) for row in rows]


class PostgresLearningRepository(ILearningRepository):
    """Async SQLAlchemy repository backed by nexus_core.nexus_learnings."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def create(self, learning: LearningRecord) -> LearningRecord:
        async with self._session_factory() as session:
            row = NexusLearningModel(
                id=learning.id,
                agent_name=learning.agent_name,
                subject_ref=learning.subject_ref,
                category=learning.category,
                summary=learning.summary,
                confidence=learning.confidence,
                scope=learning.scope,
                user_id=learning.user_id,
                status=learning.status,
                reviewer_id=learning.reviewer_id,
                review_comment=learning.review_comment,
                source_run_id=learning.source_run_id,
                created_at=learning.created_at,
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return _model_to_learning(row)

    async def get_by_id(self, learning_id: UUID) -> LearningRecord | None:
        async with self._session_factory() as session:
            row = await session.get(NexusLearningModel, learning_id)
            return _model_to_learning(row) if row is not None else None

    async def update(self, learning: LearningRecord) -> LearningRecord:
        async with self._session_factory() as session:
            row = await session.get(NexusLearningModel, learning.id)
            if row is None:
                raise LookupError(f"Learning '{learning.id}' not found.")
            row.status = learning.status
            row.reviewer_id = learning.reviewer_id
            row.review_comment = learning.review_comment
            await session.commit()
            await session.refresh(row)
            return _model_to_learning(row)

    async def list_personal(
        self,
        *,
        user_id: str,
        agent_name: str | None = None,
    ) -> list[LearningRecord]:
        async with self._session_factory() as session:
            stmt = (
                select(NexusLearningModel)
                .where(
                    NexusLearningModel.scope == "PERSONAL",
                    NexusLearningModel.user_id == user_id,
                )
                .order_by(NexusLearningModel.created_at.desc())
            )
            if agent_name is not None:
                stmt = stmt.where(NexusLearningModel.agent_name == agent_name)
            rows = (await session.execute(stmt)).scalars().all()
            return [_model_to_learning(row) for row in rows]

    async def list_global(
        self,
        *,
        agent_name: str | None = None,
        status: str | None = None,
    ) -> list[LearningRecord]:
        async with self._session_factory() as session:
            stmt = (
                select(NexusLearningModel)
                .where(NexusLearningModel.scope == "GLOBAL")
                .order_by(NexusLearningModel.created_at.desc())
            )
            if agent_name is not None:
                stmt = stmt.where(NexusLearningModel.agent_name == agent_name)
            if status is not None:
                stmt = stmt.where(NexusLearningModel.status == status)
            rows = (await session.execute(stmt)).scalars().all()
            return [_model_to_learning(row) for row in rows]
