from typing import Any
from uuid import uuid4

import httpx

from core.interfaces.mcp.i_mcp_client import IMcpClientPort


class McpClientError(RuntimeError):
    """Raised when an MCP JSON-RPC 2.0 call fails."""


class HttpMcpClient(IMcpClientPort):
    """Streamable HTTP JSON-RPC 2.0 MCP client targeting mock-bank /mcp/{server_name}."""

    def __init__(
        self,
        *,
        base_url: str,
        timeout_seconds: float = 10.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._timeout = timeout_seconds
        self._transport = transport

    def _build_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=self._base_url,
            timeout=self._timeout,
            transport=self._transport,
        )

    async def _post_rpc(
        self,
        server_name: str,
        method: str,
        params: dict[str, Any],
        *,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        payload = {
            "jsonrpc": "2.0",
            "id": uuid4().hex,
            "method": method,
            "params": params,
        }
        async with self._build_client() as client:
            try:
                response = await client.post(f"/mcp/{server_name}", json=payload, headers=headers)
                response.raise_for_status()
            except httpx.HTTPError as exc:
                raise McpClientError(f"MCP HTTP error for '{server_name}.{method}': {exc}") from exc

        body = response.json()
        if "error" in body and body["error"] is not None:
            err = body["error"]
            raise McpClientError(
                f"MCP RPC error {err.get('code')}: {err.get('message', 'Unknown error')}"
            )
        result = body.get("result")
        if not isinstance(result, dict):
            raise McpClientError(f"Unexpected MCP response payload for '{server_name}.{method}'.")
        return result

    async def list_tools(self, server_name: str) -> list[dict[str, Any]]:
        result = await self._post_rpc(server_name, "tools/list", {})
        tools = result.get("tools", [])
        return list(tools) if isinstance(tools, list) else []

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
        params: dict[str, Any] = {
            "name": tool_name,
            "arguments": arguments,
            "actor": actor,
            "correlation_id": correlation_id,
        }
        if approval_code is not None:
            params["approval_code"] = approval_code

        headers = {"X-Actor": actor}
        if correlation_id:
            headers["X-Correlation-Id"] = correlation_id

        return await self._post_rpc(server_name, "tools/call", params, headers=headers)
