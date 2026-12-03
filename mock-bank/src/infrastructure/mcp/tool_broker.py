from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from core.interfaces.events.i_event_bus import DomainEvent, IEventBus
from core.interfaces.governance.i_governance import (
    IAuditRepository,
    IPiiMasker,
    IPolicyGate,
)
from core.interfaces.mcp.i_tool_broker import IToolBroker, ToolCallRequest, ToolCallResult
from infrastructure.events.redis_streams_bus import STREAM_AUDIT_EVENTS


class ServerNotFoundError(LookupError):
    """Raised when an unknown MCP server name is requested."""


class ToolNotFoundError(LookupError):
    """Raised when an unknown MCP tool name is requested on a valid server."""


@dataclass(frozen=True, slots=True)
class McpToolSpec:
    """Definition and handler metadata for a single MCP tool."""

    name: str
    description: str
    input_schema: dict[str, Any]
    action_type: str
    target_ref_key: str
    handler: Callable[[dict[str, Any]], Awaitable[Any]]


class ToolBroker(IToolBroker):
    """Central MCP tool dispatcher enforcing PolicyGate, PiiMasker, and Audit logging."""

    def __init__(
        self,
        *,
        servers: dict[str, list[McpToolSpec]],
        policy_gate: IPolicyGate,
        pii_masker: IPiiMasker,
        audit_repo: IAuditRepository,
        event_bus: IEventBus | None = None,
    ) -> None:
        self._servers: dict[str, dict[str, McpToolSpec]] = {
            server: {spec.name: spec for spec in specs}
            for server, specs in servers.items()
        }
        self._policy_gate = policy_gate
        self._pii_masker = pii_masker
        self._audit_repo = audit_repo
        self._event_bus = event_bus

    async def _record_audit(
        self,
        *,
        event_type: str,
        actor: str,
        subject_ref: str,
        policy_name: str,
        outcome: str,
        details: dict[str, Any],
        correlation_id: str,
    ) -> None:
        masked_details = self._pii_masker.mask_payload(details)
        audit_event = await self._audit_repo.append_event(
            event_type=event_type,
            actor=actor,
            subject_ref=subject_ref,
            policy_name=policy_name,
            outcome=outcome,
            details=masked_details,
            correlation_id=correlation_id,
        )
        if self._event_bus is not None:
            await self._event_bus.publish(
                STREAM_AUDIT_EVENTS,
                DomainEvent(
                    stream=STREAM_AUDIT_EVENTS,
                    event_type=audit_event.event_type,
                    correlation_id=audit_event.correlation_id,
                    payload={
                        "audit_event_id": str(audit_event.id),
                        "event_type": audit_event.event_type,
                        "actor": audit_event.actor,
                        "subject_ref": audit_event.subject_ref,
                        "policy_name": audit_event.policy_name,
                        "outcome": audit_event.outcome,
                        "details": audit_event.details,
                        "payload_hash": audit_event.payload_hash,
                        "prev_hash": audit_event.prev_hash,
                        "correlation_id": audit_event.correlation_id,
                    },
                ),
            )

    def list_servers(self) -> list[str]:
        return sorted(self._servers.keys())

    def list_tools(self, server_name: str) -> list[dict[str, Any]]:
        tools = self._servers.get(server_name)
        if tools is None:
            raise ServerNotFoundError(f"Unknown MCP server '{server_name}'.")
        return [
            {
                "name": spec.name,
                "description": spec.description,
                "inputSchema": spec.input_schema,
            }
            for spec in tools.values()
        ]

    async def call_tool(self, request: ToolCallRequest) -> ToolCallResult:
        tools = self._servers.get(request.server_name)
        if tools is None:
            raise ServerNotFoundError(f"Unknown MCP server '{request.server_name}'.")
        spec = tools.get(request.tool_name)
        if spec is None:
            raise ToolNotFoundError(
                f"Unknown tool '{request.tool_name}' on MCP server '{request.server_name}'."
            )

        raw_target = request.arguments.get(spec.target_ref_key)
        target_ref = str(raw_target) if raw_target else request.server_name
        approval_code = request.approval_code or request.arguments.get("approval_code")
        if approval_code is not None:
            approval_code = str(approval_code)

        decision = await self._policy_gate.evaluate(
            action_type=spec.action_type,
            target_ref=target_ref,
            actor=request.actor,
            approval_code=approval_code,
        )
        if not decision.allowed:
            await self._record_audit(
                event_type=f"MCP_{spec.action_type}",
                actor=request.actor,
                subject_ref=target_ref,
                policy_name=decision.policy_name,
                outcome="DENIED",
                details={
                    "server": request.server_name,
                    "tool": request.tool_name,
                    "reason": decision.reason,
                },
                correlation_id=request.correlation_id,
            )
            return ToolCallResult(
                server_name=request.server_name,
                tool_name=request.tool_name,
                ok=False,
                result=f"HITL approval required: {decision.reason}",
                policy_mode=decision.mode,
                masked=True,
                error=decision.reason,
            )

        raw_result = await spec.handler(request.arguments)
        if raw_result is None or raw_result == [] or raw_result == {}:
            raw_result = "No matching records found."

        masked_result = self._pii_masker.mask_payload(raw_result)
        await self._record_audit(
            event_type=f"MCP_{spec.action_type}",
            actor=request.actor,
            subject_ref=target_ref,
            policy_name=decision.policy_name,
            outcome="ALLOWED",
            details={
                "server": request.server_name,
                "tool": request.tool_name,
                "approval_code": decision.approval_code,
            },
            correlation_id=request.correlation_id,
        )
        return ToolCallResult(
            server_name=request.server_name,
            tool_name=request.tool_name,
            ok=True,
            result=masked_result,
            policy_mode=decision.mode,
            masked=True,
        )
