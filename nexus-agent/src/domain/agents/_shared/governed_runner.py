import logging
from typing import Any, Protocol

from pydantic_ai import Agent, RunContext, UsageLimitExceeded, UsageLimits
from pydantic_ai.settings import ModelSettings

from core.interfaces.governance.i_token_budget import ITokenBudgetService
from core.interfaces.mcp.i_mcp_client import IMcpClientPort
from domain.services.runtime_activity import activity, current_specialist

logger = logging.getLogger(__name__)

_DEFAULT_RECOVERY_PROMPT = (
    "Tool-call budget is exhausted. Answer now using only the tool results already collected. "
    "Do not call any more tools, and state clearly what was completed and what remains unknown."
)


class BaseAgentDeps(Protocol):
    """Shared per-run dependency contract for governed Nexus specialist agents."""

    mcp_client: IMcpClientPort
    token_budget: ITokenBudgetService
    actor: str
    correlation_id: str
    max_tool_calls: int
    message_snapshot: list[Any]


def snapshot_and_budget_instructions(ctx: RunContext[Any]) -> str:
    """Snapshot message history before each model turn and report remaining tool budget."""
    ctx.deps.message_snapshot[:] = ctx.messages
    used = ctx.usage.tool_calls
    remaining = max(0, ctx.deps.max_tool_calls - used)
    return (
        f"Run context: actor={ctx.deps.actor}, "
        f"correlation_id={ctx.deps.correlation_id or 'none'}. "
        f"Tool budget: {used}/{ctx.deps.max_tool_calls} used, {remaining} remaining."
    )


async def run_governed_agent[TDeps: BaseAgentDeps](
    *,
    agent: Agent[TDeps, str],
    deps: TDeps,
    user_prompt: str,
    token_budget: ITokenBudgetService,
    tenant_id: str,
    model_name: str,
    estimated_tokens: int,
    max_tool_calls: int,
    agent_label: str,
    fallback_reply: str,
    recovery_prompt: str = _DEFAULT_RECOVERY_PROMPT,
) -> str:
    """Execute a pydantic-ai agent with token-budget reserve/reconcile and snapshot recovery."""
    est_input = max(1, int(estimated_tokens * 0.75))
    est_output = max(1, estimated_tokens - est_input)
    reservation = await token_budget.reserve(
        tenant_id=tenant_id,
        model_name=model_name,
        estimated_input_tokens=est_input,
        estimated_output_tokens=est_output,
    )
    if not reservation.allowed:
        reason = reservation.reason or "Daily token budget exceeded."
        activity.record(agent_label, "Skipped by token budget", deps.correlation_id)
        return f"{agent_label} execution skipped: {reason}"

    run_id = activity.start(agent_label, deps.correlation_id)
    context_token = current_specialist.set((agent_label, run_id))
    outcome = "Interrupted"
    actual_in = 0
    actual_out = 0
    cached = 0

    try:
        try:
            result = await agent.run(
                user_prompt,
                deps=deps,
                usage_limits=UsageLimits(tool_calls_limit=max_tool_calls),
            )
            actual_in += result.usage.input_tokens
            actual_out += result.usage.output_tokens
            cached += result.usage.cache_read_tokens
            outcome = "Response returned"
            return result.output
        except UsageLimitExceeded:
            if not deps.message_snapshot:
                logger.warning(
                    "%s hit UsageLimitExceeded with empty snapshot (corr=%s)",
                    agent_label,
                    deps.correlation_id,
                )
                outcome = "Manual review required"
                return fallback_reply
            try:
                recovery = await agent.run(
                    recovery_prompt,
                    deps=deps,
                    message_history=list(deps.message_snapshot),
                    model_settings=ModelSettings(tool_choice="none"),
                )
                actual_in += recovery.usage.input_tokens
                actual_out += recovery.usage.output_tokens
                cached += recovery.usage.cache_read_tokens
                outcome = "Recovery response returned"
                return recovery.output
            except Exception:
                logger.exception(
                    "%s snapshot recovery run failed (corr=%s)",
                    agent_label,
                    deps.correlation_id,
                )
                outcome = "Manual review required"
                return fallback_reply
        except Exception:
            logger.exception(
                "%s execution failed unexpectedly (corr=%s)",
                agent_label,
                deps.correlation_id,
            )
            outcome = "Manual review required"
            return fallback_reply
    finally:
        current_specialist.reset(context_token)
        activity.finish(agent_label, outcome, run_id)
        try:
            await token_budget.reconcile(
                tenant_id=tenant_id,
                model_name=model_name,
                reserved_php=reservation.reserved_php,
                actual_input_tokens=actual_in,
                actual_output_tokens=actual_out,
                cached_tokens=cached,
            )
        except Exception:
            logger.exception(
                "Failed to reconcile %s token budget (corr=%s)",
                agent_label,
                deps.correlation_id,
            )
