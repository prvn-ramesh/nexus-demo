from fastapi import APIRouter

from presentation.api.v1.endpoints.governance import approvals_router, audit_router
from presentation.api.v1.endpoints.health import router as health_router
from presentation.api.v1.endpoints.los import router as los_router
from presentation.api.v1.endpoints.mambu import router as mambu_router
from presentation.api.v1.endpoints.mcp import router as mcp_router
from presentation.api.v1.endpoints.ops import router as ops_router
from presentation.api.v1.endpoints.security import router as security_router

v1_router = APIRouter(prefix="/v1")
v1_router.include_router(health_router)

bank_api_router = APIRouter()
bank_api_router.include_router(mambu_router)
bank_api_router.include_router(los_router)
bank_api_router.include_router(ops_router)
bank_api_router.include_router(security_router)
bank_api_router.include_router(approvals_router)
bank_api_router.include_router(audit_router)
bank_api_router.include_router(mcp_router)
