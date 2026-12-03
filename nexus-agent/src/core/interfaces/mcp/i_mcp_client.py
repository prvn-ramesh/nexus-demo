from abc import ABC, abstractmethod
from typing import Any


class IMcpClientPort(ABC):
    """Port for invoking MCP JSON-RPC 2.0 servers on mock-bank."""

    @abstractmethod
    async def list_tools(self, server_name: str) -> list[dict[str, Any]]:
        """List available tools for a given MCP server."""

    @abstractmethod
    async def call_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        actor: str = "nexus-agent",
        approval_code: str | None = None,
        correlation_id: str = "",
    ) -> dict[str, Any]:
        """Execute a tool call on the target MCP server and return the structured result."""
