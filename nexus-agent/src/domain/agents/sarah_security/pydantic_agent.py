from pathlib import Path

from pydantic_ai import Agent, RunContext
from pydantic_ai.settings import ModelSettings

from core.config import settings
from domain.agents._shared.governed_runner import snapshot_and_budget_instructions
from domain.agents.sarah_security.deps import SarahAgentDeps
from infrastructure.llm.model_factory import get_llm_model, get_model_settings

_PROMPT_TEXT = (Path(__file__).parent / "prompt.md").read_text(encoding="utf-8")


def _select_model_settings(ctx: RunContext[SarahAgentDeps]) -> ModelSettings:
    if ctx.usage.tool_calls >= ctx.deps.max_tool_calls:
        return ModelSettings(tool_choice="none")
    return get_model_settings()


sarah_agent: Agent[SarahAgentDeps, str] = Agent(
    get_llm_model(settings.SARAH_MODEL_NAME),
    deps_type=SarahAgentDeps,
    instructions=_PROMPT_TEXT,
    model_settings=_select_model_settings,
    output_type=str,
)


@sarah_agent.instructions
def _snapshot_and_budget_instructions(ctx: RunContext[SarahAgentDeps]) -> str:
    return snapshot_and_budget_instructions(ctx)
