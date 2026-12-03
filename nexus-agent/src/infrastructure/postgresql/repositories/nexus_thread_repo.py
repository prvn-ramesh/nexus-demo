from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from core.entities.nexus import NexusMessageRecord, NexusRunRecord, NexusThreadSummary
from core.interfaces.repositories.i_nexus_thread_repo import INexusThreadRepository
from infrastructure.postgresql.models.nexus_core import (
    NexusMessageModel,
    NexusRunModel,
    NexusThreadModel,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _parse_uuid(raw: UUID | str | None) -> UUID | None:
    if raw is None:
        return None
    if isinstance(raw, UUID):
        return raw
    try:
        return UUID(str(raw))
    except ValueError:
        return None


def _model_to_message(row: NexusMessageModel) -> NexusMessageRecord:
    return NexusMessageRecord(
        id=row.id,
        thread_id=row.thread_id,
        role=row.role,
        content=row.content,
        tool_calls=dict(row.tool_calls) if row.tool_calls is not None else None,
        created_at=row.created_at,
    )


def _model_to_run(row: NexusRunModel) -> NexusRunRecord:
    return NexusRunRecord(
        id=row.id,
        thread_id=row.thread_id,
        agent_name=row.agent_name,
        correlation_id=row.correlation_id,
        trigger_type=row.trigger_type,
        status=row.status,
        input_payload=dict(row.input_payload or {}),
        output_payload=dict(row.output_payload) if row.output_payload is not None else None,
        error_message=row.error_message,
        started_at=row.started_at,
        completed_at=row.completed_at,
    )


class InMemoryNexusThreadRepository(INexusThreadRepository):
    """In-memory thread, message, and run repository for tests and local dev."""

    def __init__(self) -> None:
        self._threads: dict[UUID, NexusThreadSummary] = {}
        self._external_index: dict[str, UUID] = {}
        self._messages: dict[UUID, list[NexusMessageRecord]] = {}
        self._runs: dict[UUID, NexusRunRecord] = {}
        self._thread_runs: dict[UUID, list[UUID]] = {}

    async def get_or_create_thread(
        self,
        *,
        thread_id: UUID | str | None,
        user_id: str,
        agent_name: str = "nexus",
        title: str | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> NexusThreadSummary:
        parsed_uuid = _parse_uuid(thread_id)
        if parsed_uuid is not None and parsed_uuid in self._threads:
            return self._threads[parsed_uuid]

        ext_id = str(thread_id) if (thread_id is not None and parsed_uuid is None) else None
        if ext_id is not None and ext_id in self._external_index:
            return self._threads[self._external_index[ext_id]]

        now = _utcnow()
        new_id = parsed_uuid or uuid4()
        summary = NexusThreadSummary(
            id=new_id,
            user_id=user_id,
            agent_name=agent_name,
            title=title,
            status="ACTIVE",
            metadata_json=dict(metadata_json or {}),
            created_at=now,
            updated_at=now,
        )
        self._threads[new_id] = summary
        self._messages[new_id] = []
        self._thread_runs[new_id] = []
        if ext_id is not None:
            self._external_index[ext_id] = new_id
        return summary

    async def append_message(
        self,
        *,
        thread_id: UUID,
        role: str,
        content: str,
        tool_calls: dict[str, Any] | None = None,
    ) -> NexusMessageRecord:
        if thread_id not in self._threads:
            raise LookupError(f"Thread '{thread_id}' not found.")
        record = NexusMessageRecord(
            thread_id=thread_id,
            role=role,
            content=content,
            tool_calls=dict(tool_calls) if tool_calls is not None else None,
        )
        self._messages[thread_id].append(record)
        self._threads[thread_id].updated_at = record.created_at
        return record

    async def create_run(
        self,
        *,
        thread_id: UUID,
        agent_name: str,
        correlation_id: str,
        trigger_type: str,
        input_payload: dict[str, Any],
    ) -> NexusRunRecord:
        record = NexusRunRecord(
            thread_id=thread_id,
            agent_name=agent_name,
            correlation_id=correlation_id,
            trigger_type=trigger_type,
            status="RUNNING",
            input_payload=dict(input_payload),
        )
        self._runs[record.id] = record
        self._thread_runs.setdefault(thread_id, []).append(record.id)
        return record

    async def complete_run(
        self,
        *,
        run_id: UUID,
        status: str,
        output_payload: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> NexusRunRecord:
        existing = self._runs.get(run_id)
        if existing is None:
            raise LookupError(f"Run '{run_id}' not found.")
        updated = existing.model_copy(
            update={
                "status": status,
                "output_payload": dict(output_payload) if output_payload is not None else None,
                "error_message": error_message,
                "completed_at": _utcnow(),
            }
        )
        self._runs[run_id] = updated
        return updated

    async def get_thread_summary(self, thread_id: UUID | str) -> NexusThreadSummary | None:
        parsed_uuid = _parse_uuid(thread_id)
        resolved_id = (
            parsed_uuid
            if parsed_uuid is not None
            else self._external_index.get(str(thread_id))
        )
        if resolved_id is None or resolved_id not in self._threads:
            return None
        thread = self._threads[resolved_id]
        run_ids = self._thread_runs.get(resolved_id, [])
        return thread.model_copy(
            update={
                "messages": list(self._messages.get(resolved_id, [])),
                "runs": [self._runs[rid] for rid in run_ids if rid in self._runs],
            }
        )


class PostgresNexusThreadRepository(INexusThreadRepository):
    """Async SQLAlchemy repository backed by nexus_threads, nexus_messages, and nexus_runs."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def get_or_create_thread(
        self,
        *,
        thread_id: UUID | str | None,
        user_id: str,
        agent_name: str = "nexus",
        title: str | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> NexusThreadSummary:
        parsed_uuid = _parse_uuid(thread_id)
        ext_id = str(thread_id) if (thread_id is not None and parsed_uuid is None) else None

        async with self._session_factory() as session:
            row: NexusThreadModel | None = None
            if parsed_uuid is not None:
                row = await session.get(NexusThreadModel, parsed_uuid)
            elif ext_id is not None:
                stmt = select(NexusThreadModel).where(
                    NexusThreadModel.external_thread_id == ext_id
                )
                row = (await session.execute(stmt)).scalar_one_or_none()

            if row is None:
                row = NexusThreadModel(
                    id=parsed_uuid or uuid4(),
                    external_thread_id=ext_id,
                    agent_name=agent_name,
                    user_id=user_id,
                    title=title,
                    status="ACTIVE",
                    metadata_json=dict(metadata_json or {}),
                )
                session.add(row)
                await session.commit()
                await session.refresh(row)

            return NexusThreadSummary(
                id=row.id,
                user_id=row.user_id,
                agent_name=row.agent_name,
                title=row.title,
                status=row.status,
                metadata_json=dict(row.metadata_json or {}),
                created_at=row.created_at,
                updated_at=row.updated_at,
            )

    async def append_message(
        self,
        *,
        thread_id: UUID,
        role: str,
        content: str,
        tool_calls: dict[str, Any] | None = None,
    ) -> NexusMessageRecord:
        async with self._session_factory() as session:
            row = NexusMessageModel(
                id=uuid4(),
                thread_id=thread_id,
                role=role,
                content=content,
                tool_calls=dict(tool_calls) if tool_calls is not None else None,
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return _model_to_message(row)

    async def create_run(
        self,
        *,
        thread_id: UUID,
        agent_name: str,
        correlation_id: str,
        trigger_type: str,
        input_payload: dict[str, Any],
    ) -> NexusRunRecord:
        async with self._session_factory() as session:
            row = NexusRunModel(
                id=uuid4(),
                thread_id=thread_id,
                agent_name=agent_name,
                correlation_id=correlation_id,
                trigger_type=trigger_type,
                status="RUNNING",
                input_payload=dict(input_payload),
            )
            session.add(row)
            await session.commit()
            await session.refresh(row)
            return _model_to_run(row)

    async def complete_run(
        self,
        *,
        run_id: UUID,
        status: str,
        output_payload: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> NexusRunRecord:
        async with self._session_factory() as session:
            row = await session.get(NexusRunModel, run_id)
            if row is None:
                raise LookupError(f"Run '{run_id}' not found.")
            row.status = status
            row.output_payload = dict(output_payload) if output_payload is not None else None
            row.error_message = error_message
            row.completed_at = _utcnow()
            await session.commit()
            await session.refresh(row)
            return _model_to_run(row)

    async def get_thread_summary(self, thread_id: UUID | str) -> NexusThreadSummary | None:
        parsed_uuid = _parse_uuid(thread_id)
        async with self._session_factory() as session:
            row: NexusThreadModel | None = None
            if parsed_uuid is not None:
                row = await session.get(NexusThreadModel, parsed_uuid)
            else:
                stmt = select(NexusThreadModel).where(
                    NexusThreadModel.external_thread_id == str(thread_id)
                )
                row = (await session.execute(stmt)).scalar_one_or_none()

            if row is None:
                return None

            msg_stmt = (
                select(NexusMessageModel)
                .where(NexusMessageModel.thread_id == row.id)
                .order_by(NexusMessageModel.created_at.asc())
            )
            run_stmt = (
                select(NexusRunModel)
                .where(NexusRunModel.thread_id == row.id)
                .order_by(NexusRunModel.started_at.asc())
            )
            msg_rows = (await session.execute(msg_stmt)).scalars().all()
            run_rows = (await session.execute(run_stmt)).scalars().all()

            return NexusThreadSummary(
                id=row.id,
                user_id=row.user_id,
                agent_name=row.agent_name,
                title=row.title,
                status=row.status,
                metadata_json=dict(row.metadata_json or {}),
                created_at=row.created_at,
                updated_at=row.updated_at,
                messages=[_model_to_message(m) for m in msg_rows],
                runs=[_model_to_run(r) for r in run_rows],
            )
