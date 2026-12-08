"""FastAPI application factory serving APIs, WebSocket stream, and Web UI."""

from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.api.container import AppContainer
from src.api.routes_config import create_config_router
from src.api.routes_import import create_import_router
from src.api.routes_meeting import create_meeting_router
from src.api.routes_qa import create_qa_router
from src.api.ws_stream import create_ws_router


def _resolve_static_root(web_dir: Optional[Path]) -> Path:
    """Resolve frontend static root, preferring React build output over legacy web/."""
    if web_dir is not None:
        return web_dir
    project_root = Path(__file__).resolve().parents[2]
    react_dist = project_root / "frontend" / "dist"
    if (react_dist / "index.html").is_file():
        return react_dist
    return project_root / "web"


def create_app(
    container: Optional[AppContainer] = None,
    web_dir: Optional[Path] = None,
) -> FastAPI:
    """Create configured FastAPI app with optional injected AppContainer for testing."""
    app_container = container or AppContainer.create()
    static_root = _resolve_static_root(web_dir)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await app.state.container.shutdown()

    app = FastAPI(
        title="腾讯会议 AI 纪要助手",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.container = app_container

    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_container.config.server.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(create_qa_router())
    app.include_router(create_import_router())
    app.include_router(create_meeting_router())
    app.include_router(create_config_router())
    app.include_router(create_ws_router())

    if static_root.exists():
        @app.middleware("http")
        async def disable_static_cache(request, call_next):
            response = await call_next(request)
            if request.url.path == "/" or request.url.path.startswith("/static/"):
                response.headers["Cache-Control"] = "no-cache, must-revalidate"
            return response

        app.mount("/static", StaticFiles(directory=str(static_root)), name="static")

        @app.get("/", include_in_schema=False)
        async def serve_index() -> FileResponse:
            return FileResponse(
                static_root / "index.html",
                headers={"Cache-Control": "no-cache, must-revalidate"},
            )

    @app.get("/health")
    async def healthcheck() -> dict:
        return {"status": "ok"}

    return app
