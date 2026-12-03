from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from presentation.api.v1.endpoints.health import router as health_router
from presentation.api.v1.endpoints.ui import router as ui_router
from presentation.api.v1.router import bank_api_router, v1_router

_CORS_ORIGINS = [
    "http://localhost:8000",
    "http://localhost:8001",
    "http://127.0.0.1:8000",
    "http://127.0.0.1:8001",
    "*",
]


def create_app() -> FastAPI:
    """Create and configure the FastAPI application."""
    app = FastAPI(title="Mock Bank API", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=_CORS_ORIGINS,
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.include_router(health_router)
    app.include_router(ui_router)
    app.include_router(v1_router)
    app.include_router(bank_api_router)
    return app


app = create_app()
