from fastapi import APIRouter

from core.config import settings

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check() -> dict[str, object]:
    """Return service health and active non-secret runtime metadata."""
    provider = (
        "gemini"
        if settings.USE_GEMINI
        else "anthropic"
        if settings.USE_ANTHROPIC
        else "groq"
        if settings.USE_GROQ
        else "bedrock"
    )
    return {
        "status": "ok",
        "service": "nexus-agent",
        "environment": settings.ENVIRONMENT,
        "llm_provider": provider,
        "aws_region": settings.AWS_REGION,
    }
