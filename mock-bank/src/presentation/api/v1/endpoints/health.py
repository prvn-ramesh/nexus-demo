from typing import Annotated

from fastapi import APIRouter, Depends

from container.dependencies import get_health_service
from domain.services.health_service import HealthService

router = APIRouter(tags=["health"])


@router.get("/health")
def health_check(
    service: Annotated[HealthService, Depends(get_health_service)],
) -> dict[str, object]:
    """Return service health and sanitized infrastructure targets."""
    return service.get_status()
