from functools import lru_cache

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    ENVIRONMENT: str = Field(default="development")
    LOG_LEVEL: str = Field(default="INFO")

    # Database & Redis
    NEXUS_DATABASE_URL: str = Field(
        default="postgresql+asyncpg://nexus:nexus@localhost:5432/nexus"
    )
    REDIS_URL: str = Field(default="redis://localhost:6379/0")

    # Mock Bank MCP Gateway
    MOCK_BANK_BASE_URL: str = Field(default="http://localhost:8000")
    MCP_TIMEOUT_SECONDS: float = Field(default=10.0, gt=0)

    # Authentication (fail-closed unless DEV_AUTH_BYPASS=true)
    ENTRA_TENANT_ID: str | None = Field(default=None)
    ENTRA_CLIENT_ID: str | None = Field(default=None)
    API_AUTH_TOKEN: str | None = Field(default=None)
    DEV_AUTH_BYPASS: bool = Field(default=False)

    # LLM Provider Flags (mutually exclusive; all False defaults to AWS Bedrock)
    USE_GEMINI: bool = Field(default=False)
    USE_ANTHROPIC: bool = Field(default=False)
    USE_GROQ: bool = Field(default=False)

    GEMINI_API_KEY: str | None = Field(default=None)
    ANTHROPIC_API_KEY: str | None = Field(default=None)
    ANTHROPIC_WORKSPACE_ID: str | None = Field(default=None)
    GROQ_API_KEY: str | None = Field(default=None)

    GEMINI_THINKING_LEVEL: str = Field(default="MINIMAL")
    ENABLE_PROMPT_CACHING: bool = Field(default=True)
    PROMPT_CACHE_TTL_MINUTES: int = Field(default=5, gt=0)
    DEFAULT_MAX_TOKENS: int = Field(default=2048, gt=0)

    # AWS Bedrock
    AWS_ACCESS_KEY_ID: str | None = Field(default=None)
    AWS_SECRET_ACCESS_KEY: str | None = Field(default=None)
    AWS_REGION: str = Field(default="ap-southeast-1")
    AWS_ENDPOINT_URL: str | None = Field(default=None)
    BEDROCK_READ_TIMEOUT_SECONDS: float = Field(default=30.0, gt=0)
    BEDROCK_CONNECT_TIMEOUT_SECONDS: float = Field(default=5.0, gt=0)

    # Per-Agent Model Names
    FRANK_MODEL_NAME: str = Field(default="global.anthropic.claude-sonnet-4-5-20250929-v1:0")
    LOUIS_MODEL_NAME: str = Field(default="global.anthropic.claude-sonnet-4-5-20250929-v1:0")
    SARAH_MODEL_NAME: str = Field(default="global.anthropic.claude-haiku-4-5-20251001-v1:0")
    CHARLIE_MODEL_NAME: str = Field(default="global.anthropic.claude-haiku-4-5-20251001-v1:0")
    NEXUS_MODEL_NAME: str = Field(default="global.anthropic.claude-sonnet-4-5-20250929-v1:0")

    # Token Budget Governance (PHP)
    TOKEN_BUDGET_DAILY_PHP_CAP: float = Field(default=5000.0, gt=0)
    TOKEN_BUDGET_WARN_RATIO: float = Field(default=0.80, gt=0, le=1.0)

    # Fraud Engine
    FRAUD_DEDUP_COOLDOWN_SECONDS: int = Field(default=600, ge=0)

    # Observability & Voice
    LANGFUSE_ENABLED: bool = Field(default=False)
    LANGFUSE_PUBLIC_KEY: str | None = Field(default=None)
    LANGFUSE_SECRET_KEY: str | None = Field(default=None)
    LANGFUSE_BASE_URL: str = Field(default="https://cloud.langfuse.com")

    LIVEKIT_URL: str | None = Field(default=None)
    LIVEKIT_API_KEY: str | None = Field(default=None)
    LIVEKIT_API_SECRET: str | None = Field(default=None)

    # Peer Bridges (Una CX & Data Prism Analytics)
    UNA_BASE_URL: str | None = Field(default=None)
    DATAPRISM_BASE_URL: str | None = Field(default=None)
    PEER_BRIDGE_TIMEOUT_SECONDS: float = Field(default=8.0, gt=0)

    @model_validator(mode="after")
    def _validate_exclusive_llm_provider(self) -> "Settings":
        enabled = [
            name
            for name, flag in (
                ("USE_GEMINI", self.USE_GEMINI),
                ("USE_ANTHROPIC", self.USE_ANTHROPIC),
                ("USE_GROQ", self.USE_GROQ),
            )
            if flag
        ]
        if len(enabled) > 1:
            joined = ", ".join(enabled)
            raise ValueError(
                f"LLM provider flags are mutually exclusive; got multiple enabled: {joined}"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings."""
    return Settings()


settings = get_settings()
