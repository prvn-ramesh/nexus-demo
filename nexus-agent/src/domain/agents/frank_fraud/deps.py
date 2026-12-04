from dataclasses import dataclass, field
from typing import Any

from core.interfaces.governance.i_token_budget import ITokenBudgetService
from core.interfaces.mcp.i_mcp_client import IMcpClientPort


@dataclass(slots=True)
class FrankAgentDeps:
    """Per-run dependencies and message snapshot state for FrankAgent."""

    mcp_client: IMcpClientPort
    token_budget: ITokenBudgetService
    actor: str = "frank-agent"
    correlation_id: str = ""
    max_tool_calls: int = 8
    ticket_after_response: bool = False
    message_snapshot: list[Any] = field(default_factory=list)
