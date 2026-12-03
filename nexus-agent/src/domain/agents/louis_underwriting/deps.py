from dataclasses import dataclass, field
from typing import Any

from core.interfaces.governance.i_token_budget import ITokenBudgetService
from core.interfaces.mcp.i_mcp_client import IMcpClientPort


@dataclass(slots=True)
class LouisAgentDeps:
    """Per-run dependencies and message snapshot state for LouisAgent."""

    mcp_client: IMcpClientPort
    token_budget: ITokenBudgetService
    actor: str = "louis-agent"
    correlation_id: str = ""
    max_tool_calls: int = 10
    message_snapshot: list[Any] = field(default_factory=list)
