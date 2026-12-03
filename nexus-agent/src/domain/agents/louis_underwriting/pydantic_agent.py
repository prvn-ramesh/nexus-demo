from pathlib import Path

from pydantic_ai import Agent, RunContext
from pydantic_ai.settings import ModelSettings

from core.config import settings
from domain.agents._shared.governed_runner import snapshot_and_budget_instructions
from domain.agents.louis_underwriting.deps import LouisAgentDeps
from infrastructure.llm.model_factory import get_llm_model, get_model_settings

_PROMPT_TEXT = (Path(__file__).parent / "prompt.md").read_text(encoding="utf-8")


def _select_model_settings(ctx: RunContext[LouisAgentDeps]) -> ModelSettings:
    if ctx.usage.tool_calls >= ctx.deps.max_tool_calls:
        return ModelSettings(tool_choice="none")
    return get_model_settings()


louis_agent: Agent[LouisAgentDeps, str] = Agent(
    get_llm_model(settings.LOUIS_MODEL_NAME),
    deps_type=LouisAgentDeps,
    instructions=_PROMPT_TEXT,
    model_settings=_select_model_settings,
    output_type=str,
)


@louis_agent.instructions
def _snapshot_and_budget_instructions(ctx: RunContext[LouisAgentDeps]) -> str:
    return snapshot_and_budget_instructions(ctx)
