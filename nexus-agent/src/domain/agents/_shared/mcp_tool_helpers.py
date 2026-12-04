from typing import Any

from pydantic_ai import RunContext

from domain.services.runtime_activity import activity, current_specialist


def unwrap_mcp_result(
    result: dict[str, Any] | None,
    *,
    empty_message: str,
) -> dict[str, Any] | list[Any] | str:
    """Normalize MCP tool responses and ensure tools never return [], {}, or None."""
    if not result:
        return empty_message

    if "structuredContent" in result:
        structured = result["structuredContent"]
        if structured is None or structured == [] or structured == {} or structured == "":
            return empty_message
        if isinstance(structured, (dict, list, str)):
            return structured
        return str(structured)

    if "content" in result and isinstance(result["content"], list):
        texts = [
            str(item["text"])
            for item in result["content"]
            if isinstance(item, dict) and item.get("text")
        ]
        if texts:
            return "\n".join(texts)
        return empty_message

    return result


async def call_mcp_tool(
    ctx: RunContext[Any],
    *,
    server_name: str,
    tool_name: str,
    arguments: dict[str, Any],
    empty_message: str,
) -> dict[str, Any] | list[Any] | str:
    """Invoke an MCP tool via ctx.deps.mcp_client and normalize empty/error responses."""
    specialist = current_specialist.get()
    if specialist:
        activity.record(specialist[0], f"Tool call · {server_name}.{tool_name}", specialist[1])
    try:
        raw = await ctx.deps.mcp_client.call_tool(
            server_name,
            tool_name,
            arguments,
            actor=ctx.deps.actor,
            correlation_id=ctx.deps.correlation_id,
        )
    except (OSError, RuntimeError, ValueError) as exc:
        if specialist:
            activity.record(specialist[0], f"Tool failed · {tool_name}", specialist[1])
        return f"MCP tool '{tool_name}' failed: {exc}"
    return unwrap_mcp_result(raw, empty_message=empty_message)
