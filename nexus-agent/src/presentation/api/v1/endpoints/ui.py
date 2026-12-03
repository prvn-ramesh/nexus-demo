from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["ui"])

_UI_INDEX_PATH = Path(__file__).resolve().parents[3] / "ui" / "index.html"


@router.get("/ui", response_class=HTMLResponse, include_in_schema=False)
def serve_console_ui() -> HTMLResponse:
    """Serve the single-file NEXUS CXO & Multi-Agent Control Console UI."""
    return HTMLResponse(content=_UI_INDEX_PATH.read_text(encoding="utf-8"))
