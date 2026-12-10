"""System endpoints: app version info, bundled release notes and update checks."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request

from src.core.app_update import AppUpdateChecker, UpdateCheckError
from src.shared.version import build_app_info, get_app_version, load_release_notes

logger = logging.getLogger(__name__)


def _get_checker(request: Request) -> AppUpdateChecker:
    checker = getattr(request.app.state, "update_checker", None)
    if checker is None:
        raise HTTPException(status_code=503, detail="版本检查服务未初始化")
    return checker


def create_system_router() -> APIRouter:
    """Create router exposing /api/system/app-info, /release-notes and /update/check."""
    router = APIRouter(prefix="/api/system", tags=["system"])

    @router.get("/app-info")
    async def get_app_info() -> dict:
        return build_app_info()

    @router.get("/release-notes")
    async def get_release_notes() -> dict:
        return {"version": get_app_version(), "content": load_release_notes()}

    @router.get("/update/check")
    async def check_update(request: Request) -> dict:
        checker = _get_checker(request)
        try:
            return await checker.check()
        except UpdateCheckError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except Exception as exc:  # noqa: BLE001 - surface unexpected errors as 502 with a log trail
            logger.exception("检查更新出现未预期错误")
            raise HTTPException(status_code=502, detail=f"检查更新失败: {exc}") from exc

    return router
