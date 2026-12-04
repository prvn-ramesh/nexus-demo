import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, Field

from container.dependencies import get_tool_broker
from core.interfaces.mcp.i_tool_broker import IToolBroker, ToolCallRequest
from infrastructure.mcp.tool_broker import ServerNotFoundError, ToolNotFoundError

router = APIRouter(prefix="/mcp", tags=["mcp"])


class JsonRpcRequest(BaseModel):
    jsonrpc: str = "2.0"
    id: str | int | None = None
    method: str
    params: dict[str, Any] = Field(default_factory=dict)


def _rpc_error(req_id: str | int | None, code: int, message: str) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": code, "message": message},
    }


@router.post("/{server_name}")
async def handle_mcp_jsonrpc(
    server_name: str,
    rpc: JsonRpcRequest,
    tool_broker: Annotated[IToolBroker, Depends(get_tool_broker)],
    x_actor: Annotated[str | None, Header()] = None,
    x_correlation_id: Annotated[str | None, Header()] = None,
) -> dict[str, Any]:
    """Streamable HTTP MCP JSON-RPC 2.0 endpoint supporting tools/list and tools/call."""
    if rpc.jsonrpc != "2.0":
        return _rpc_error(rpc.id, -32600, "Invalid Request: jsonrpc must be '2.0'.")

    try:
        if rpc.method == "tools/list":
            tools = tool_broker.list_tools(server_name)
            return {"jsonrpc": "2.0", "id": rpc.id, "result": {"tools": tools}}

        if rpc.method == "tools/call":
            tool_name = str(rpc.params.get("name", "")).strip()
            if not tool_name:
                return _rpc_error(rpc.id, -32602, "Invalid params: 'name' is required.")
            arguments = dict(rpc.params.get("arguments") or {})
            actor = str(rpc.params.get("actor") or x_actor or "agent")
            approval_code = rpc.params.get("approval_code")
            correlation_id = str(rpc.params.get("correlation_id") or x_correlation_id or "")

            call_result = await tool_broker.call_tool(
                ToolCallRequest(
                    server_name=server_name,
                    tool_name=tool_name,
                    arguments=arguments,
                    actor=actor,
                    approval_code=str(approval_code) if approval_code else None,
                    correlation_id=correlation_id,
                )
            )
            text_payload = (
                call_result.result
                if isinstance(call_result.result, str)
                else json.dumps(call_result.result, default=str)
            )
            return {
                "jsonrpc": "2.0",
                "id": rpc.id,
                "result": {
                    "content": [{"type": "text", "text": text_payload}],
                    "structuredContent": call_result.result,
                    "isError": not call_result.ok,
                    "policyMode": call_result.policy_mode,
                    "masked": call_result.masked,
                    "error": call_result.error,
                },
            }

        return _rpc_error(rpc.id, -32601, f"Method '{rpc.method}' not found.")
    except (ServerNotFoundError, ToolNotFoundError) as exc:
        return _rpc_error(rpc.id, -32601, str(exc))
    except (KeyError, LookupError, ValueError, TypeError) as exc:
        return _rpc_error(rpc.id, -32602, f"Invalid params: {exc}")
