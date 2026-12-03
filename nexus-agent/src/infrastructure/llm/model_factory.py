from typing import Any

from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from core.config import Settings, settings


def _build_bedrock_client(s: Settings, read_timeout: float | None = None) -> Any:
    import boto3
    from botocore.config import Config

    boto_config = Config(
        tcp_keepalive=True,
        retries={"max_attempts": 3, "mode": "standard"},
        max_pool_connections=25,
        read_timeout=read_timeout or s.BEDROCK_READ_TIMEOUT_SECONDS,
        connect_timeout=s.BEDROCK_CONNECT_TIMEOUT_SECONDS,
    )
    return boto3.client(
        service_name="bedrock-runtime",
        region_name=s.AWS_REGION,
        aws_access_key_id=s.AWS_ACCESS_KEY_ID,
        aws_secret_access_key=s.AWS_SECRET_ACCESS_KEY,
        endpoint_url=s.AWS_ENDPOINT_URL,
        config=boto_config,
    )


def get_llm_model(
    model_name: str,
    read_timeout: float | None = None,
    *,
    app_settings: Settings | None = None,
) -> Model:
    """Build a pydantic-ai Model matching UNO's provider flags (defaults to AWS Bedrock)."""
    s = app_settings or settings

    if s.USE_GEMINI:
        from pydantic_ai.models.google import GoogleModel
        from pydantic_ai.providers.google import GoogleProvider

        return GoogleModel(
            model_name,
            provider=GoogleProvider(api_key=s.GEMINI_API_KEY or "unset-gemini-key"),
        )

    if s.USE_ANTHROPIC:
        from anthropic import AsyncAnthropic
        from pydantic_ai.models.anthropic import AnthropicModel
        from pydantic_ai.providers.anthropic import AnthropicProvider

        headers = (
            {"anthropic-workspace-id": s.ANTHROPIC_WORKSPACE_ID}
            if s.ANTHROPIC_WORKSPACE_ID
            else None
        )
        return AnthropicModel(
            model_name,
            provider=AnthropicProvider(
                anthropic_client=AsyncAnthropic(
                    api_key=s.ANTHROPIC_API_KEY or "",
                    default_headers=headers,
                )
            ),
        )

    if s.USE_GROQ:
        from pydantic_ai.models.groq import GroqModel
        from pydantic_ai.providers.groq import GroqProvider

        return GroqModel(
            model_name,
            provider=GroqProvider(api_key=s.GROQ_API_KEY or "unset-groq-key"),
        )

    from pydantic_ai.models.bedrock import BedrockConverseModel
    from pydantic_ai.providers.bedrock import BedrockProvider

    return BedrockConverseModel(
        model_name,
        provider=BedrockProvider(
            bedrock_client=_build_bedrock_client(s, read_timeout=read_timeout)
        ),
    )


def get_model_settings(
    max_tokens: int | None = None,
    *,
    app_settings: Settings | None = None,
) -> ModelSettings:
    """Build provider-specific ModelSettings matching UNO's thinking & prompt-caching defaults."""
    s = app_settings or settings
    resolved_max_tokens = max_tokens or s.DEFAULT_MAX_TOKENS
    ttl_str = f"{s.PROMPT_CACHE_TTL_MINUTES}m"

    if s.USE_GEMINI:
        from pydantic_ai.models.google import GoogleModelSettings

        return GoogleModelSettings(
            max_tokens=resolved_max_tokens,
            google_thinking_config={
                "thinking_level": s.GEMINI_THINKING_LEVEL,
                "include_thoughts": False,
            },
        )

    if s.USE_ANTHROPIC:
        from pydantic_ai.models.anthropic import AnthropicModelSettings

        if s.ENABLE_PROMPT_CACHING:
            return AnthropicModelSettings(
                max_tokens=resolved_max_tokens,
                anthropic_cache_instructions=ttl_str,
                anthropic_cache_tool_definitions=ttl_str,
                anthropic_cache_messages=ttl_str,
            )
        return AnthropicModelSettings(max_tokens=resolved_max_tokens)

    if s.USE_GROQ:
        from pydantic_ai.models.groq import GroqModelSettings

        return GroqModelSettings(max_tokens=resolved_max_tokens)

    from pydantic_ai.models.bedrock import BedrockModelSettings

    if s.ENABLE_PROMPT_CACHING:
        return BedrockModelSettings(
            max_tokens=resolved_max_tokens,
            bedrock_cache_instructions=True,
            bedrock_cache_tool_definitions=True,
            bedrock_cache_messages=True,
        )
    return BedrockModelSettings(max_tokens=resolved_max_tokens)
