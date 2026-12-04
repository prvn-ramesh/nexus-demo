from fastapi import APIRouter

from presentation.api.v1.endpoints.activity import router as activity_router
from presentation.api.v1.endpoints.agents import router as agents_router
from presentation.api.v1.endpoints.health import router as health_router
from presentation.api.v1.endpoints.nexus import router as nexus_router
from presentation.api.v1.endpoints.sops import router as sops_router
from presentation.api.v1.endpoints.triggers import router as triggers_router
from presentation.api.v1.endpoints.voice import router as voice_router

v1_router = APIRouter(prefix="/v1")
v1_router.include_router(health_router)
v1_router.include_router(activity_router)
v1_router.include_router(triggers_router)
v1_router.include_router(agents_router)
v1_router.include_router(sops_router)
v1_router.include_router(nexus_router)
v1_router.include_router(voice_router)
