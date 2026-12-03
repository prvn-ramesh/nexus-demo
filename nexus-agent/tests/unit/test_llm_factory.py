import pytest
from pydantic import ValidationError
from pydantic_ai.models.anthropic import AnthropicModel, AnthropicModelSettings
from pydantic_ai.models.bedrock import BedrockConverseModel, BedrockModelSettings
from pydantic_ai.models.google import GoogleModel, GoogleModelSettings
from pydantic_ai.models.groq import GroqModel, GroqModelSettings

from core.config import Settings
from infrastructure.llm.model_factory import get_llm_model, get_model_settings


def test_default_bedrock_selection() -> None:
    cfg = Settings(_env_file=None)
    assert cfg.AWS_REGION == "ap-southeast-1"
    model = get_llm_model(cfg.NEXUS_MODEL_NAME, app_settings=cfg)
    model_settings = get_model_settings(app_settings=cfg)

    assert isinstance(model, BedrockConverseModel)
    assert isinstance(model_settings, dict)
    assert model_settings.get("bedrock_cache_instructions") is True
    assert BedrockModelSettings.__name__ == "BedrockModelSettings"


def test_use_gemini_selection() -> None:
    cfg = Settings(
        _env_file=None,
        USE_GEMINI=True,
        GEMINI_API_KEY="test-gemini-key",
        GEMINI_THINKING_LEVEL="MINIMAL",
    )
    model = get_llm_model("gemini-2.5-flash", app_settings=cfg)
    model_settings = get_model_settings(max_tokens=1024, app_settings=cfg)

    assert isinstance(model, GoogleModel)
    assert model_settings["max_tokens"] == 1024
    assert model_settings["google_thinking_config"] == {
        "thinking_level": "MINIMAL",
        "include_thoughts": False,
    }
    assert GoogleModelSettings.__name__ == "GoogleModelSettings"


def test_use_anthropic_selection_with_workspace_and_cache() -> None:
    cfg = Settings(
        _env_file=None,
        USE_ANTHROPIC=True,
        ANTHROPIC_API_KEY="test-anthropic-key",
        ANTHROPIC_WORKSPACE_ID="wrkspc_test123",
        ENABLE_PROMPT_CACHING=True,
        PROMPT_CACHE_TTL_MINUTES=5,
    )
    model = get_llm_model("claude-sonnet-4-5", app_settings=cfg)
    model_settings = get_model_settings(app_settings=cfg)

    assert isinstance(model, AnthropicModel)
    assert model_settings["anthropic_cache_instructions"] == "5m"
    assert model_settings["anthropic_cache_tool_definitions"] == "5m"
    assert model_settings["anthropic_cache_messages"] == "5m"
    assert AnthropicModelSettings.__name__ == "AnthropicModelSettings"


def test_use_groq_selection() -> None:
    cfg = Settings(_env_file=None, USE_GROQ=True, GROQ_API_KEY="test-groq-key")
    model = get_llm_model("llama-3.3-70b-versatile", app_settings=cfg)
    model_settings = get_model_settings(max_tokens=512, app_settings=cfg)

    assert isinstance(model, GroqModel)
    assert model_settings["max_tokens"] == 512
    assert GroqModelSettings.__name__ == "GroqModelSettings"


@pytest.mark.parametrize(
    ("flags"),
    [
        {"USE_GEMINI": True, "USE_ANTHROPIC": True},
        {"USE_GEMINI": True, "USE_GROQ": True},
        {"USE_ANTHROPIC": True, "USE_GROQ": True},
        {"USE_GEMINI": True, "USE_ANTHROPIC": True, "USE_GROQ": True},
    ],
)
def test_mutually_exclusive_provider_flags_fail(flags: dict[str, bool]) -> None:
    with pytest.raises(ValidationError, match="mutually exclusive"):
        Settings(_env_file=None, **flags)
