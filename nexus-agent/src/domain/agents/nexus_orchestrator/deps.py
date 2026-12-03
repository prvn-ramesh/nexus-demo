import asyncio
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from core.entities.nexus import NexusStreamEvent
from core.interfaces.agents.bridges.i_peer_bridges import (
    IDataPrismBridgePort,
    IUnaBridgePort,
)
from core.interfaces.agents.charlie_compliance.i_charlie_agent import ICharlieAgent
from core.interfaces.agents.frank_fraud.i_frank_agent import IFrankAgent
from core.interfaces.agents.louis_underwriting.i_louis_agent import ILouisAgent
from core.interfaces.agents.sarah_security.i_sarah_agent import ISarahAgent
from core.interfaces.governance.i_token_budget import ITokenBudgetService
from core.interfaces.mcp.i_mcp_client import IMcpClientPort


@dataclass(slots=True)
class NexusAgentDeps:
    """Per-run dependencies, streaming queue, and evidence state for NexusOrchestrator."""

    frank: IFrankAgent
    louis: ILouisAgent
    sarah: ISarahAgent
    charlie: ICharlieAgent
    una: IUnaBridgePort
    dataprism: IDataPrismBridgePort
    mcp_client: IMcpClientPort
    token_budget: ITokenBudgetService
    actor: str = "nexus-orchestrator"
    caller_roles: list[str] = field(default_factory=list)
    channel: str = "web"
    correlation_id: str = ""
    thread_id: UUID | None = None
    event_queue: asyncio.Queue[NexusStreamEvent | None] | None = None
    agents_invoked: list[str] = field(default_factory=list)
    evidence_cards: list[dict[str, Any]] = field(default_factory=list)
    max_tool_calls: int = 8
    message_snapshot: list[Any] = field(default_factory=list)
