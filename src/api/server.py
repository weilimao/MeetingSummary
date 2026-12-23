"""FastAPI application factory serving APIs, WebSocket stream, and Web UI."""

from __future__ import annotations

from contextlib import asynccontextmanager
import os
from pathlib import Path
import secrets
from typing import Optional
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from src.api.container import AppContainer
from src.adapters.github_release import GitHubReleaseSource
from src.api.routes_audio import create_audio_router
from src.api.routes_config import create_config_router
from src.api.routes_gpu_runtime import create_gpu_runtime_router
from src.api.routes_import import create_import_router
from src.api.routes_mcp import create_mcp_router
from src.api.routes_meeting import create_meeting_router
from src.api.routes_qa import create_qa_router
from src.api.routes_quick_answer import create_quick_answer_router
from src.api.routes_system import create_system_router
from src.api.ws_stream import create_ws_router
from src.core.app_update import AppUpdateChecker
from src.shared.paths import get_bundle_root
from src.shared.version import APP_REPO_NAME, APP_REPO_OWNER, get_app_version


def _resolve_static_root(web_dir: Optional[Path]) -> Path:
    """Resolve frontend static root, preferring React build output over legacy web/."""
    if web_dir is not None:
        return web_dir
    project_root = get_bundle_root()
    react_dist = project_root / "frontend" / "dist"
    if (react_dist / "index.html").is_file():
        return react_dist
    return project_root / "web"


def create_app(
    container: Optional[AppContainer] = None,
    web_dir: Optional[Path] = None,
    update_checker: Optional[AppUpdateChecker] = None,
) -> FastAPI:
    """Create configured FastAPI app with optional injected AppContainer / update checker for testing."""
    app_container = container or AppContainer.create()
    static_root = _resolve_static_root(web_dir)
    app_version = get_app_version()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await app.state.container.shutdown()

    app = FastAPI(
        title="AI 会议笔记 - 通用会议纪要助手",
        version=app_version,
        lifespan=lifespan,
    )
    app.state.container = app_container
    app.state.update_checker = update_checker or AppUpdateChecker(
        GitHubReleaseSource(APP_REPO_OWNER, APP_REPO_NAME),
        app_version,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_container.config.server.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(create_qa_router())
    app.include_router(create_quick_answer_router())
    app.include_router(create_import_router())
    app.include_router(create_meeting_router())
    app.include_router(create_audio_router())
    app.include_router(create_config_router())
    app.include_router(create_gpu_runtime_router())
    app.include_router(create_system_router())
    app.include_router(create_mcp_router(app_container.config.mcp.endpoint_path))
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

    @app.post("/api/system/shutdown", include_in_schema=False)
    async def graceful_shutdown(
        x_shutdown_token: str = Header(default=""),
    ) -> dict:
        expected = os.getenv("TXHY_SHUTDOWN_TOKEN", "").strip()
        if not expected or not secrets.compare_digest(x_shutdown_token.strip(), expected):
            raise HTTPException(status_code=403, detail="Forbidden")
        cb = getattr(app.state, "request_shutdown", None)
        if callable(cb):
            cb()
        return {"ok": True}

    return app
