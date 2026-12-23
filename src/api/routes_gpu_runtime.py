"""REST endpoints for installing, monitoring, cancelling, relocating, and removing the GPU runtime."""

from __future__ import annotations

from pathlib import Path
import sys
from typing import Literal
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel, Field

from src.api.container import AppContainer
from src.shared.gpu_runtime_paths import (
    check_runtime_path_health,
    get_gpu_runtime_dir,
    save_custom_gpu_runtime_dir,
)


class InstallGpuRuntimeRequest(BaseModel):
    mirror: Literal["cn", "official"] = "cn"
    download_models: bool = True
    runtime_dir: str = Field(default="", max_length=500)


class UpdateGpuRuntimeLocationRequest(BaseModel):
    runtime_dir: str = Field(default="", max_length=500)
    reset_to_default: bool = False


def _get_container(request: Request) -> AppContainer:
    return request.app.state.container


def _assert_cuda_platform() -> None:
    if sys.platform == "darwin":
        raise HTTPException(
            status_code=400,
            detail="macOS 平台不支持 NVIDIA CUDA 独显运行模块，请使用通用无独显模式 (CPU ONNX) 或云端 ASR。",
        )


def create_gpu_runtime_router() -> APIRouter:
    router = APIRouter(prefix="/api/config/gpu/runtime", tags=["gpu-runtime"])

    @router.get("/status")
    async def get_gpu_runtime_status(request: Request) -> dict:
        c = _get_container(request)
        payload = c.gpu_runtime_installer.status_payload()
        payload["worker_running"] = c.gpu_worker_manager.is_running
        payload["cuda_supported"] = sys.platform != "darwin"
        return payload

    @router.put("/location")
    async def update_gpu_runtime_location(
        body: UpdateGpuRuntimeLocationRequest,
        request: Request,
    ) -> dict:
        _assert_cuda_platform()
        c = _get_container(request)
        if c.gpu_runtime_installer.installing:
            raise HTTPException(status_code=409, detail="独显模块正在安装中，无法修改安装目录。")
        if c.pipeline.active_session is not None:
            raise HTTPException(status_code=409, detail="请先停止当前会议监听，再修改独显模块安装目录。")

        c.gpu_worker_manager.stop()
        if body.reset_to_default or not body.runtime_dir.strip():
            save_custom_gpu_runtime_dir(None)
            target = get_gpu_runtime_dir()
        else:
            candidate = Path(body.runtime_dir.strip()).expanduser().resolve()
            if candidate.exists() and not candidate.is_dir():
                raise HTTPException(status_code=400, detail=f"目标路径不是文件夹：{candidate}")
            target = save_custom_gpu_runtime_dir(candidate) or get_gpu_runtime_dir()

        health = check_runtime_path_health(target)
        payload = c.gpu_runtime_installer.status_payload(target)
        payload["worker_running"] = c.gpu_worker_manager.is_running
        payload["free_bytes"] = health.free_bytes
        payload["path_warnings"] = health.warnings
        return {"ok": True, **payload}

    @router.post("/install")
    async def install_gpu_runtime(
        body: InstallGpuRuntimeRequest,
        request: Request,
        background_tasks: BackgroundTasks,
    ) -> dict:
        _assert_cuda_platform()
        c = _get_container(request)
        if c.gpu_runtime_installer.installing:
            return {
                "started": False,
                "installing": True,
                "message": c.gpu_runtime_installer.stage_message or "独显运行模块正在安装中，请稍候。",
                "progress": c.gpu_runtime_installer.get_progress(),
            }

        target = (
            Path(body.runtime_dir.strip()).expanduser().resolve()
            if body.runtime_dir.strip()
            else get_gpu_runtime_dir()
        )
        health = check_runtime_path_health(target)
        if not health.disk_space_ok:
            raise HTTPException(status_code=400, detail=health.warnings[0])

        c.gpu_worker_manager.stop()
        background_tasks.add_task(
            c.gpu_runtime_installer.install,
            mirror=body.mirror,
            download_models=body.download_models,
            asr_model=c.config.asr.funasr_model,
            punc_model=c.config.asr.funasr_punc_model,
            speaker_model=c.config.speaker.campp_model,
            target_dir=target,
        )
        return {
            "started": True,
            "installing": True,
            "runtime_dir": str(target),
            "message": "已开始后台下载并安装独立 GPU 运行模块。",
            "progress": c.gpu_runtime_installer.get_progress(),
        }

    @router.post("/cancel")
    async def cancel_gpu_runtime_install(request: Request) -> dict:
        c = _get_container(request)
        cancelled = c.gpu_runtime_installer.cancel()
        return {
            "ok": True,
            "cancelled": cancelled,
            "installing": c.gpu_runtime_installer.installing,
        }

    @router.delete("")
    async def uninstall_gpu_runtime(request: Request) -> dict:
        _assert_cuda_platform()
        c = _get_container(request)
        if c.gpu_runtime_installer.installing:
            raise HTTPException(status_code=409, detail="请先取消或等待当前安装结束，再卸载独显模块。")
        if c.pipeline.active_session is not None:
            raise HTTPException(status_code=409, detail="请先停止当前会议监听，再卸载独显模块。")

        c.gpu_worker_manager.stop()
        switched_to_cpu = False
        if c.config.runtime_mode == "gpu_large" or c.config.asr.provider == "funasr":
            c.apply_runtime_mode("light_cpu")
            c.persist_config()
            switched_to_cpu = True

        try:
            result = c.gpu_runtime_installer.uninstall()
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        return {**result, "switched_to_cpu": switched_to_cpu}

    return router
