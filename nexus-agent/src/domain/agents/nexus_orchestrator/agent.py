import asyncio
import logging
from collections.abc import AsyncIterator
from uuid import UUID

from core.config import settings
from core.entities.nexus import NexusAskResult, NexusStreamEvent
from core.interfaces.agents.bridges.i_peer_bridges import (
    IDataPrismBridgePort,
    IUnaBridgePort,
)
from core.interfaces.agents.charlie_compliance.i_charlie_agent import ICharlieAgent
from core.interfaces.agents.frank_fraud.i_frank_agent import IFrankAgent
from core.interfaces.agents.louis_underwriting.i_louis_agent import ILouisAgent
from core.interfaces.agents.nexus_orchestrator.i_nexus_orchestrator import INexusOrchestrator
from core.interfaces.agents.sarah_security.i_sarah_agent import ISarahAgent
from core.interfaces.governance.i_token_budget import ITokenBudgetService
from core.interfaces.mcp.i_mcp_client import IMcpClientPort
from core.interfaces.repositories.i_nexus_thread_repo import INexusThreadRepository
from domain.agents._shared.governed_runner import run_governed_agent
from domain.agents.nexus_orchestrator import tools as _tools  # noqa: F401
from domain.agents.nexus_orchestrator.deps import NexusAgentDeps
from domain.agents.nexus_orchestrator.limits import NexusLimits
from domain.agents.nexus_orchestrator.pydantic_agent import nexus_agent

logger = logging.getLogger(__name__)

_FALLBACK_FAILURE_REPLY = (
    "Nexus could not complete executive orchestration due to an internal execution error. "
    "Please retry or consult the relevant department lead directly."
)


class NexusOrchestrator(INexusOrchestrator):
    """Domain orchestrator for Nexus, UNO's CXO Executive Assistant."""

    def __init__(
        self,
        *,
        frank: IFrankAgent,
        louis: ILouisAgent,
        sarah: ISarahAgent,
        charlie: ICharlieAgent,
        una: IUnaBridgePort,
        dataprism: IDataPrismBridgePort,
        mcp_client: IMcpClientPort,
        token_budget: ITokenBudgetService,
        thread_repo: INexusThreadRepository,
        limits: NexusLimits | None = None,
        tenant_id: str = "uno-ph",
        model_name: str | None = None,
    ) -> None:
        self._frank = frank
        self._louis = louis
        self._sarah = sarah
        self._charlie = charlie
        self._una = una
        self._dataprism = dataprism
        self._mcp_client = mcp_client
        self._token_budget = token_budget
        self._thread_repo = thread_repo
        self._limits = limits or NexusLimits()
        self._tenant_id = tenant_id
        self._model_name = model_name or settings.NEXUS_MODEL_NAME

    async def _execute_turn(
        self,
        *,
        actor: str,
        user_prompt: str,
        caller_roles: list[str] | None,
        channel: str,
        thread_id: UUID | str | None,
        correlation_id: str,
        event_queue: asyncio.Queue[NexusStreamEvent | None] | None,
    ) -> NexusAskResult:
        roles = list(caller_roles or [])
        thread = await self._thread_repo.get_or_create_thread(
            thread_id=thread_id,
            user_id=actor,
            agent_name="nexus",
            title=user_prompt.strip()[:120] or "Nexus Executive Query",
            metadata_json={"channel": channel},
        )
        await self._thread_repo.append_message(
            thread_id=thread.id,
            role="user",
            content=user_prompt,
        )
        run = await self._thread_repo.create_run(
            thread_id=thread.id,
            agent_name="nexus",
            correlation_id=correlation_id,
            trigger_type=f"NEXUS_{channel.strip().upper() or 'WEB'}",
            input_payload={
                "user_prompt": user_prompt,
                "channel": channel,
                "caller_roles": roles,
            },
        )

        if event_queue is not None:
            event_queue.put_nowait(
                NexusStreamEvent(
                    event_type="routing",
                    thread_id=thread.id,
                    correlation_id=correlation_id,
                    agent="nexus",
                    title="Routing executive inquiry",
                    data={"channel": channel, "caller_roles": roles},
                )
            )

        deps = NexusAgentDeps(
            frank=self._frank,
            louis=self._louis,
            sarah=self._sarah,
            charlie=self._charlie,
            una=self._una,
            dataprism=self._dataprism,
            mcp_client=self._mcp_client,
            token_budget=self._token_budget,
            actor=actor,
            caller_roles=roles,
            channel=channel,
            correlation_id=correlation_id,
            thread_id=thread.id,
            event_queue=event_queue,
            max_tool_calls=self._limits.max_tool_calls,
        )

        try:
            answer = await run_governed_agent(
                agent=nexus_agent,
                deps=deps,
                user_prompt=user_prompt,
                token_budget=self._token_budget,
                tenant_id=self._tenant_id,
                model_name=self._model_name,
                estimated_tokens=self._limits.estimated_tokens,
                max_tool_calls=self._limits.max_tool_calls,
                agent_label="Nexus",
                fallback_reply=_FALLBACK_FAILURE_REPLY,
            )
            await self._thread_repo.append_message(
                thread_id=thread.id,
                role="assistant",
                content=answer,
                tool_calls={
                    "agents_invoked": list(deps.agents_invoked),
                    "evidence_cards": list(deps.evidence_cards),
                },
            )
            await self._thread_repo.complete_run(
                run_id=run.id,
                status="COMPLETED",
                output_payload={
                    "answer": answer,
                    "agents_invoked": list(deps.agents_invoked),
                    "evidence_cards": list(deps.evidence_cards),
                },
            )
        except Exception as exc:
            logger.exception("Nexus turn persistence/execution error (corr=%s)", correlation_id)
            try:
                await self._thread_repo.complete_run(
                    run_id=run.id,
                    status="FAILED",
                    error_message=str(exc),
                )
            except Exception:
                logger.exception("Failed to mark Nexus run FAILED (run_id=%s)", run.id)
            raise

        result = NexusAskResult(
            thread_id=thread.id,
            run_id=run.id,
            actor=actor,
            channel=channel,
            correlation_id=correlation_id,
            answer=answer,
            agents_invoked=list(deps.agents_invoked),
            evidence_cards=list(deps.evidence_cards),
        )
        if event_queue is not None:
            event_queue.put_nowait(
                NexusStreamEvent(
                    event_type="final_answer",
                    thread_id=thread.id,
                    correlation_id=correlation_id,
                    agent="nexus",
                    title="Executive response ready",
                    data=result.model_dump(mode="json"),
                )
            )
        return result

    async def respond(
        self,
        actor: str,
        *,
        user_prompt: str,
        caller_roles: list[str] | None = None,
        channel: str = "web",
        thread_id: UUID | str | None = None,
        correlation_id: str = "",
    ) -> NexusAskResult:
        return await self._execute_turn(
            actor=actor,
            user_prompt=user_prompt,
            caller_roles=caller_roles,
            channel=channel,
            thread_id=thread_id,
            correlation_id=correlation_id,
            event_queue=None,
        )

    async def stream_ask(
        self,
        actor: str,
        *,
        user_prompt: str,
        caller_roles: list[str] | None = None,
        channel: str = "web",
        thread_id: UUID | str | None = None,
        correlation_id: str = "",
    ) -> AsyncIterator[NexusStreamEvent]:
        queue: asyncio.Queue[NexusStreamEvent | None] = asyncio.Queue()

        async def _runner() -> None:
            try:
                await self._execute_turn(
                    actor=actor,
                    user_prompt=user_prompt,
                    caller_roles=caller_roles,
                    channel=channel,
                    thread_id=thread_id,
                    correlation_id=correlation_id,
                    event_queue=queue,
                )
            except Exception as exc:
                queue.put_nowait(
                    NexusStreamEvent(
                        event_type="error",
                        correlation_id=correlation_id,
                        agent="nexus",
                        title="Orchestration error",
                        data={"error": str(exc)},
                    )
                )
            finally:
                queue.put_nowait(None)

        task = asyncio.create_task(_runner())
        try:
            while True:
                event = await queue.get()
                if event is None:
                    break
                yield event
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
