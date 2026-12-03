from typing import Any, Protocol, runtime_checkable

from pydantic import BaseModel, Field


class ToolCallRequest(BaseModel):
    """Normalized request dispatched through the MCP ToolBroker."""

    server_name: str
    tool_name: str
    arguments: dict[str, Any] = Field(default_factory=dict)
    actor: str = "system"
    approval_code: str | None = None
    correlation_id: str = ""


class ToolCallResult(BaseModel):
    """Result returned from the MCP ToolBroker after policy, masking, and auditing."""

    server_name: str
    tool_name: str
    ok: bool
    result: Any
    policy_mode: str = "AUTONOMOUS"
    masked: bool = True
    error: str | None = None


@runtime_checkable
class IToolBroker(Protocol):
    """Port for policy-gated, PII-masked, audited MCP tool invocation."""

    def list_servers(self) -> list[str]: ...

    def list_tools(self, server_name: str) -> list[dict[str, Any]]: ...

    async def call_tool(self, request: ToolCallRequest) -> ToolCallResult: ...
