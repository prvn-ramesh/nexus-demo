from pathlib import Path

from pydantic_ai import Agent, RunContext
from pydantic_ai.settings import ModelSettings

from core.config import settings
from domain.agents._shared.governed_runner import snapshot_and_budget_instructions
from domain.agents.charlie_compliance.deps import CharlieAgentDeps
from infrastructure.llm.model_factory import get_llm_model, get_model_settings

_PROMPT_TEXT = (Path(__file__).parent / "prompt.md").read_text(encoding="utf-8")


def _select_model_settings(ctx: RunContext[CharlieAgentDeps]) -> ModelSettings:
    if ctx.usage.tool_calls >= ctx.deps.max_tool_calls:
        return ModelSettings(tool_choice="none")
    return get_model_settings()


charlie_agent: Agent[CharlieAgentDeps, str] = Agent(
    get_llm_model(settings.CHARLIE_MODEL_NAME),
    deps_type=CharlieAgentDeps,
    instructions=_PROMPT_TEXT,
    model_settings=_select_model_settings,
    output_type=str,
)


@charlie_agent.instructions
def _snapshot_and_budget_instructions(ctx: RunContext[CharlieAgentDeps]) -> str:
    return snapshot_and_budget_instructions(ctx)
