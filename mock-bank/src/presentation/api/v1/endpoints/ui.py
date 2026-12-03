from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

router = APIRouter(tags=["ui"])

_UI_HTML_PATH = Path(__file__).resolve().parents[3] / "ui" / "index.html"


@lru_cache(maxsize=1)
def _load_ui_html() -> str:
    return _UI_HTML_PATH.read_text(encoding="utf-8")


@router.get("/ui", response_class=HTMLResponse, include_in_schema=False)
async def operations_console_ui() -> HTMLResponse:
    """Serve the zero-build UNO Mock Bank Operations Console UI."""
    return HTMLResponse(content=_load_ui_html())
