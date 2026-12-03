import asyncio
import json
from typing import Any

from pydantic_ai import RunContext

from core.entities.nexus import NexusEventType, NexusStreamEvent
from domain.agents._shared.mcp_tool_helpers import call_mcp_tool
from domain.agents.nexus_orchestrator.deps import NexusAgentDeps
from domain.agents.nexus_orchestrator.pydantic_agent import nexus_agent

_SPECIALIST_LABELS: dict[str, str] = {
    "frank": "Frank (Fraud & AFASA)",
    "louis": "Louis (Credit & Underwriting)",
    "sarah": "Sarah (SecOps & SBOM)",
    "charlie": "Charlie (BSP Compliance)",
    "una": "Una (Customer Experience)",
    "dataprism": "Data Prism (BI & Analytics)",
}

_SPECIALIST_ALLOWED_ROLES: dict[str, frozenset[str]] = {
    "frank": frozenset({"FRAUD_ANALYST", "RISK_LEAD", "CXO", "ADMIN", "AUDITOR"}),
    "louis": frozenset({"CREDIT_OFFICER", "LENDING_OPS", "CXO", "ADMIN", "AUDITOR"}),
    "sarah": frozenset({"SECOPS", "CISO", "CXO", "ADMIN", "AUDITOR"}),
    "charlie": frozenset({"COMPLIANCE_OFFICER", "CCO", "CXO", "ADMIN", "AUDITOR"}),
    "una": frozenset(
        {
            "CXO",
            "ADMIN",
            "AUDITOR",
            "CX_LEAD",
            "FRAUD_ANALYST",
            "RISK_LEAD",
            "CREDIT_OFFICER",
            "LENDING_OPS",
            "COMPLIANCE_OFFICER",
            "CCO",
        }
    ),
    "dataprism": frozenset(
        {
            "CXO",
            "ADMIN",
            "AUDITOR",
            "FRAUD_ANALYST",
            "RISK_LEAD",
            "CREDIT_OFFICER",
            "LENDING_OPS",
            "SECOPS",
            "CISO",
            "COMPLIANCE_OFFICER",
            "CCO",
        }
    ),
}

_ESCALATION_ALLOWED_ROLES: frozenset[str] = frozenset(
    {
        "CXO",
        "ADMIN",
        "RISK_LEAD",
        "FRAUD_ANALYST",
        "LENDING_OPS",
        "CREDIT_OFFICER",
        "CISO",
        "SECOPS",
        "CCO",
        "COMPLIANCE_OFFICER",
    }
)


def _caller_role_set(ctx: RunContext[NexusAgentDeps]) -> set[str]:
    return {role.strip().upper() for role in ctx.deps.caller_roles if role and role.strip()}


def _emit_event(
    ctx: RunContext[NexusAgentDeps],
    *,
    event_type: NexusEventType,
    agent: str | None = None,
    title: str | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    queue = ctx.deps.event_queue
    if queue is None:
        return
    queue.put_nowait(
        NexusStreamEvent(
            event_type=event_type,
            thread_id=ctx.deps.thread_id,
            correlation_id=ctx.deps.correlation_id,
            agent=agent,
            title=title,
            data=dict(data or {}),
        )
    )


def _normalize_agent_key(raw: str) -> str:
    cleaned = raw.strip().lower().replace("-", "_").replace(" ", "_")
    if cleaned in {"data_prism", "dataprism"}:
        return "dataprism"
    return cleaned


def _normalize_payload(raw: Any, *, empty_message: str) -> dict[str, Any] | list[Any] | str:
    if raw is None or raw == "" or raw == [] or raw == {}:
        return empty_message
    if isinstance(raw, str):
        stripped = raw.strip()
        return stripped if stripped else empty_message
    if isinstance(raw, (dict, list)):
        return raw
    return str(raw)


def _format_tool_text(payload: dict[str, Any] | list[Any] | str) -> str:
    if isinstance(payload, str):
        return payload
    return json.dumps(payload, default=str)


def _summarize_for_card(payload: dict[str, Any] | list[Any] | str) -> str:
    if isinstance(payload, str):
        return payload[:320]
    if isinstance(payload, dict) and isinstance(payload.get("summary"), str):
        return payload["summary"][:320]
    return json.dumps(payload, default=str)[:320]


async def _invoke_specialist(
    ctx: RunContext[NexusAgentDeps],
    specialist_key: str,
    query: str,
) -> str:
    key = _normalize_agent_key(specialist_key)
    label = _SPECIALIST_LABELS.get(key)
    if label is None:
        supported = ", ".join(_SPECIALIST_LABELS.keys())
        return f"Unknown specialist '{specialist_key}'; supported specialists: {supported}."

    allowed_roles = _SPECIALIST_ALLOWED_ROLES[key]
    caller_roles = _caller_role_set(ctx)
    if not (caller_roles & allowed_roles):
        return (
            f"Access denied: caller roles {sorted(caller_roles) or ['NONE']} lack permission "
            f"to consult {label}."
        )

    if key not in ctx.deps.agents_invoked:
        ctx.deps.agents_invoked.append(key)

    _emit_event(
        ctx,
        event_type="agent_joined",
        agent=key,
        title=f"{label} joined investigation",
        data={"agent": key, "label": label, "query": query},
    )

    try:
        if key == "frank":
            raw: Any = await ctx.deps.frank.respond(
                ctx.deps.actor,
                user_prompt=query,
                correlation_id=ctx.deps.correlation_id,
            )
        elif key == "louis":
            raw = await ctx.deps.louis.respond(
                ctx.deps.actor,
                user_prompt=query,
                correlation_id=ctx.deps.correlation_id,
            )
        elif key == "sarah":
            raw = await ctx.deps.sarah.respond(
                ctx.deps.actor,
                user_prompt=query,
                correlation_id=ctx.deps.correlation_id,
            )
        elif key == "charlie":
            raw = await ctx.deps.charlie.respond(
                ctx.deps.actor,
                user_prompt=query,
                correlation_id=ctx.deps.correlation_id,
            )
        elif key == "una":
            raw = await ctx.deps.una.query_cx_summary(
                topic=query,
                actor=ctx.deps.actor,
                correlation_id=ctx.deps.correlation_id,
            )
        else:
            raw = await ctx.deps.dataprism.query_analytics(
                question=query,
                actor=ctx.deps.actor,
                correlation_id=ctx.deps.correlation_id,
            )
    except (OSError, RuntimeError, ValueError) as exc:
        err_msg = f"{label} consultation failed: {exc}"
        _emit_event(
            ctx,
            event_type="error",
            agent=key,
            title=f"{label} unavailable",
            data={"agent": key, "error": str(exc)},
        )
        return err_msg

    normalized = _normalize_payload(raw, empty_message=f"No findings returned by {label}.")
    card = {
        "agent": key,
        "title": f"{label} Findings",
        "summary": _summarize_for_card(normalized),
        "data": normalized if isinstance(normalized, dict) else {"output": normalized},
    }
    ctx.deps.evidence_cards.append(card)
    _emit_event(
        ctx,
        event_type="evidence_card",
        agent=key,
        title=card["title"],
        data=card,
    )
    return _format_tool_text(normalized)


@nexus_agent.tool
async def consult_frank(ctx: RunContext[NexusAgentDeps], query: str) -> str:
    """Consult Frank on fraud anomalies, watchlist flags, or AFASA 4-hour holds."""
    return await _invoke_specialist(ctx, "frank", query)


@nexus_agent.tool
async def consult_louis(ctx: RunContext[NexusAgentDeps], query: str) -> str:
    """Consult Louis on loan applications, KYC/income verification, or underwriting."""
    return await _invoke_specialist(ctx, "louis", query)


@nexus_agent.tool
async def consult_sarah(ctx: RunContext[NexusAgentDeps], query: str) -> str:
    """Consult Sarah on SecOps threats, reachable SBOM CVEs, or anomalous PATs."""
    return await _invoke_specialist(ctx, "sarah", query)


@nexus_agent.tool
async def consult_charlie(ctx: RunContext[NexusAgentDeps], query: str) -> str:
    """Consult Charlie on BSP regulatory circulars, product impact, or filings."""
    return await _invoke_specialist(ctx, "charlie", query)


@nexus_agent.tool
async def consult_una(ctx: RunContext[NexusAgentDeps], topic: str) -> str:
    """Query Una for customer experience (CX) sentiment, NPS, and complaint escalations."""
    return await _invoke_specialist(ctx, "una", topic)


@nexus_agent.tool
async def consult_data_prism(ctx: RunContext[NexusAgentDeps], question: str) -> str:
    """Query Data Prism for executive BI metrics, disbursements, deposits, or NPL KPIs."""
    return await _invoke_specialist(ctx, "dataprism", question)


@nexus_agent.tool
async def consult_specialists_parallel(
    ctx: RunContext[NexusAgentDeps],
    queries: dict[str, str],
) -> str:
    """Consult multiple UNO specialists concurrently via asyncio.gather."""
    items = [(agent_name, q.strip()) for agent_name, q in queries.items() if q and q.strip()]
    if not items:
        return (
            "No specialist queries provided; specify at least one of "
            "frank, louis, sarah, charlie, una, or dataprism."
        )

    results = await asyncio.gather(
        *[_invoke_specialist(ctx, agent_name, q) for agent_name, q in items]
    )
    sections = [
        f"[{agent_name}] {res}" for (agent_name, _), res in zip(items, results, strict=True)
    ]
    return "\n\n".join(sections)


@nexus_agent.tool
async def escalate_approval_priority(
    ctx: RunContext[NexusAgentDeps],
    target_ref: str,
    directive: str,
    approval_code: str = "",
    channel_name: str = "exec-escalations",
    project_key: str = "EXEC",
) -> str:
    """Escalate priority of a pending HITL decision via Teams and Jira without bypassing HITL."""
    caller_roles = _caller_role_set(ctx)
    if not (caller_roles & _ESCALATION_ALLOWED_ROLES):
        return (
            f"Access denied: caller roles {sorted(caller_roles) or ['NONE']} lack permission "
            "to escalate HITL approval priority."
        )

    if not target_ref.strip() or not directive.strip():
        return "Escalation requires both a non-empty target_ref and directive."

    _emit_event(
        ctx,
        event_type="tool_call",
        agent="nexus",
        title="Escalating pending HITL approval priority",
        data={
            "tool": "escalate_approval_priority",
            "target_ref": target_ref,
            "approval_code": approval_code,
        },
    )

    ref_label = f"{target_ref} ({approval_code})" if approval_code else target_ref
    teams_result, jira_result = await asyncio.gather(
        call_mcp_tool(
            ctx,
            server_name="enterprise_tools",
            tool_name="post_teams_alert",
            arguments={
                "channel_name": channel_name,
                "subject": f"PRIORITY ESCALATION: {ref_label}",
                "body": (
                    f"Executive directive from {ctx.deps.actor}: {directive}. "
                    "HITL human review remains mandatory and is NOT bypassed."
                ),
                "sender": "Nexus CXO Orchestrator",
                "severity": "CRITICAL",
            },
            empty_message=f"Priority alert dispatched to '{channel_name}'.",
        ),
        call_mcp_tool(
            ctx,
            server_name="enterprise_tools",
            tool_name="create_jira_issue",
            arguments={
                "project_key": project_key,
                "summary": f"Expedite HITL Approval: {ref_label}",
                "description": (
                    f"Executive escalation by {ctx.deps.actor}: {directive}\n"
                    f"Target: {target_ref}\n"
                    f"Approval Code: {approval_code or 'pending lookup'}\n"
                    "Governance: HITL approval remains strictly required (not bypassed)."
                ),
                "issue_type": "Task",
                "priority": "Highest",
                "labels": ["cxo-escalation", "hitl-pending", "nexus"],
            },
            empty_message=f"Priority Jira ticket opened in '{project_key}'.",
        ),
    )

    payload = {
        "target_ref": target_ref,
        "approval_code": approval_code or None,
        "directive": directive,
        "hitl_required": True,
        "hitl_bypassed": False,
        "teams_alert": teams_result,
        "jira_issue": jira_result,
    }
    _emit_event(
        ctx,
        event_type="approval_prompt",
        agent="nexus",
        title=f"HITL Review Expedited for {ref_label}",
        data=payload,
    )
    return (
        f"Priority escalation recorded for {ref_label}; HITL human approval remains mandatory "
        f"(not bypassed). Details: {json.dumps(payload, default=str)}"
    )
