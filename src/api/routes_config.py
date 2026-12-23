"""REST endpoints for AI API profiles, voiceprint registry, audio devices, and tmeet."""

from __future__ import annotations

import asyncio
import base64
import binascii
from dataclasses import asdict
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
from typing import Literal, Optional
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request, Response
import httpx
from pydantic import BaseModel, Field

from src.api.container import AppContainer
from src.api.routes_mcp import normalize_mcp_path
from src.core.audio_capture import list_audio_devices, record_default_mic_sample
from src.core.windows_audio_endpoints import get_windows_default_endpoints
from src.core.audio_loader import decode_audio_bytes
from src.core.mcp_service import MeetingMcpService
from src.core.storage_migrator import migrate_data_directory, validate_target_directory
from src.core.summarizer import create_llm_provider
from src.core.summary_sections import DETAIL_PROFILES
from src.shared.config import LLMProfileConfig
from src.shared.gpu_installer import (
    build_gpu_install_commands,
    build_gpu_install_script,
    inspect_gpu_models,
    probe_nvidia_hardware,
)
from src.shared.gpu_runtime_installer import (
    inspect_gpu_runtime,
    resolve_active_gpu_cache_dir as _resolve_active_gpu_cache_dir,
    run_managed_precache,
)
from src.shared.languages import get_language_preset, list_language_presets
from src.shared.model_manager import inspect_local_models
from src.shared.paths import (
    ENV_DATA_DIR,
    get_bundle_root,
    get_data_root,
    get_default_data_root,
    is_frozen,
    load_custom_data_dir,
    resolve_config_path,
    save_custom_data_dir,
)


class UpdateLLMProfileRequest(BaseModel):
    profile_name: str = Field(min_length=1, max_length=64)
    provider: Literal["openai", "anthropic"]
    base_url: str = Field(min_length=1, max_length=300)
    api_key: str = Field(default="", max_length=300)
    model: str = Field(min_length=1, max_length=120)
    temperature: float = Field(default=0.2, ge=0.0, le=2.0)
    max_tokens: int = Field(default=4096, ge=128, le=32768)
    set_active: bool = True
    summary_detail_level: Optional[Literal["compact", "standard", "detailed", "exhaustive"]] = None


class FetchLLMModelsRequest(BaseModel):
    profile_name: str = Field(default="openai_default", max_length=64)
    provider: Literal["openai", "anthropic"]
    base_url: str = Field(default="", max_length=300)
    api_key: str = Field(default="", max_length=300)


class UpdateSummaryConfigRequest(BaseModel):
    summary_detail_level: Optional[Literal["compact", "standard", "detailed", "exhaustive"]] = None
    enable_incremental_summary: Optional[bool] = None
    summary_interval_seconds: Optional[int] = Field(default=None, ge=15, le=3600)
    summary_min_new_turns: Optional[int] = Field(default=None, ge=1, le=200)


class UpdateASRConfigRequest(BaseModel):
    provider: Optional[Literal["sherpa_onnx", "funasr", "openai"]] = None
    device: Optional[str] = Field(default=None, max_length=32)
    language: Optional[str] = Field(default=None, max_length=32)
    enable_speech_gate: Optional[bool] = None
    silero_vad_threshold: Optional[float] = Field(default=None, ge=0.1, le=0.95)
    sherpa_num_threads: Optional[int] = Field(default=None, ge=1, le=8)
    hotwords: Optional[str] = Field(default=None, max_length=2000)
    openai_base_url: Optional[str] = Field(default=None, max_length=300)
    openai_api_key: str = Field(default="", max_length=300)
    openai_model: Optional[str] = Field(default=None, max_length=120)


class UpdateRuntimeModeRequest(BaseModel):
    mode: Literal["light_cpu", "gpu_large"]


class UpdatePowerProfileRequest(BaseModel):
    cpu_threads: int = Field(ge=1, le=8)


class UpdateSpeakerConfigRequest(BaseModel):
    local_multi_speaker: Optional[bool] = None
    registry_match_threshold: Optional[float] = Field(default=None, ge=0.42, le=0.85)
    cluster_match_threshold: Optional[float] = Field(default=None, ge=0.42, le=0.85)
    enable_speaker_split: Optional[bool] = None
    sherpa_num_threads: Optional[int] = Field(default=None, ge=1, le=8)


class UpdateAudioChannelsRequest(BaseModel):
    enable_mic: Optional[bool] = None
    enable_loopback: Optional[bool] = None
    mic_device_name: Optional[str] = Field(default=None, max_length=256)
    loopback_device_name: Optional[str] = Field(default=None, max_length=256)


class EnrollVoiceprintRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=64)
    role: str = Field(default="团队成员", max_length=64)
    duration_seconds: float = Field(default=3.0, ge=1.5, le=6.0)


class ImportVoiceprintRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=64)
    role: str = Field(default="团队成员", max_length=64)
    filename: str = Field(min_length=1, max_length=255)
    audio_base64: str = Field(min_length=1, max_length=28_000_000)


class UpdateStorageLocationRequest(BaseModel):
    data_dir: str = Field(default="", max_length=500)
    migrate_existing: bool = True
    reset_to_default: bool = False


class BrowseDirectoryRequest(BaseModel):
    initial_dir: str = Field(default="", max_length=500)


def _open_macos_folder_dialog(initial_dir: str) -> str:
    """Open a native macOS Finder folder selection dialog via AppleScript."""
    escaped = initial_dir.replace("\\", "\\\\").replace('"', '\\"')
    default_clause = (
        f' default location (POSIX file "{escaped}")'
        if initial_dir and Path(initial_dir).exists()
        else ""
    )
    script = (
        f'set chosenFolder to choose folder with prompt "选择 AI 会议笔记 数据与模型存储文件夹"{default_clause}\n'
        'return POSIX path of chosenFolder'
    )
    proc = subprocess.run(
        ["osascript", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        err_text = (proc.stderr or "").strip()
        # User clicked Cancel (-128) -> return empty string so API reports cancelled=True
        if "-128" in err_text or "User canceled" in err_text or "用户已取消" in err_text:
            return ""
        raise RuntimeError(err_text or "打开 Finder 文件夹选择器失败")
    return proc.stdout.strip().rstrip("/") or "/"


def _open_windows_folder_dialog(initial_dir: str) -> str:
    """Open a foreground Windows folder selection dialog without flashing a console."""
    if sys.platform == "darwin":
        return _open_macos_folder_dialog(initial_dir)
    if sys.platform != "win32":
        raise RuntimeError("当前系统不支持图形化目录选择框，请手动输入文件夹路径。")
    ps_script = (
        "Add-Type -AssemblyName System.Windows.Forms; "
        "$owner = New-Object System.Windows.Forms.Form; "
        "$owner.TopMost = $true; "
        "$dlg = New-Object System.Windows.Forms.FolderBrowserDialog; "
        "$dlg.Description = '选择 AI 会议笔记 数据与模型存储文件夹'; "
        "$dlg.ShowNewFolderButton = $true; "
        "if ($env:TXHY_BROWSE_INITIAL_DIR -and (Test-Path $env:TXHY_BROWSE_INITIAL_DIR)) { "
        "$dlg.SelectedPath = $env:TXHY_BROWSE_INITIAL_DIR }; "
        "$res = $dlg.ShowDialog($owner); "
        "$owner.Dispose(); "
        "if ($res -eq [System.Windows.Forms.DialogResult]::OK) { Write-Output $dlg.SelectedPath }"
    )
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.run(
        ["powershell.exe", "-NoProfile", "-STA", "-Command", ps_script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "TXHY_BROWSE_INITIAL_DIR": initial_dir},
        creationflags=creationflags,
        timeout=120,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(proc.stderr.strip() or "打开文件夹选择器失败")
    return proc.stdout.strip()


def _probe_capabilities() -> dict:
    has_sherpa = importlib.util.find_spec("sherpa_onnx") is not None
    has_funasr = importlib.util.find_spec("funasr") is not None
    has_modelscope = importlib.util.find_spec("modelscope") is not None
    has_torch = importlib.util.find_spec("torch") is not None
    cuda_available = False
    gpu_name = None
    if has_torch:
        try:
            import torch

            cuda_available = bool(torch.cuda.is_available())
            if cuda_available:
                gpu_name = torch.cuda.get_device_name(0)
        except Exception:
            cuda_available = False
    hw_detected, hw_name = probe_nvidia_hardware() if sys.platform != "darwin" else (False, None)
    managed = inspect_gpu_runtime() if sys.platform != "darwin" else None
    in_process_ready = (not is_frozen()) and has_funasr and has_torch and cuda_available
    managed_installed = bool(managed and managed.installed)
    runtime_mode = "in_process" if (not is_frozen() and has_funasr) else ("managed_runtime" if managed_installed else "none")
    if runtime_mode == "managed_runtime" and managed is not None:
        has_funasr = True
        has_modelscope = has_modelscope or managed.modelscope_installed
        has_torch = has_torch or managed.torch_installed
        cuda_available = managed.cuda_available
        gpu_name = gpu_name or managed.gpu_name
    if cuda_available and not hw_detected:
        hw_detected = True
        hw_name = hw_name or gpu_name
    return {
        "platform": sys.platform,
        "cuda_supported": sys.platform != "darwin",
        "sherpa_onnx_installed": has_sherpa,
        "funasr_installed": has_funasr,
        "modelscope_installed": has_modelscope,
        "torch_installed": has_torch,
        "cuda_available": cuda_available,
        "gpu_name": gpu_name,
        "nvidia_gpu_detected": hw_detected,
        "hardware_gpu_name": hw_name,
        "gpu_large_ready": in_process_ready or (managed_installed and bool(managed and managed.cuda_available)),
        "gpu_runtime_mode": runtime_mode,
        "gpu_runtime_installed": managed_installed,
        "gpu_runtime_dir": managed.runtime_dir if managed is not None else "",
        "is_frozen": is_frozen(),
    }


def _get_local_models_payload(c: AppContainer) -> dict:
    status = inspect_local_models(
        c.config.asr.sherpa_model_dir,
        c.config.speaker.sherpa_speaker_model,
        c.config.asr.silero_vad_model,
    )
    return {
        **asdict(status),
        "downloading": c.model_downloader.downloading,
        "last_error": c.model_downloader.last_error,
        "progress": c.model_downloader.get_progress(),
    }


def _get_gpu_models_payload(c: AppContainer) -> dict:
    status = inspect_gpu_models(
        cache_dir=_resolve_active_gpu_cache_dir(),
        asr_model=c.config.asr.funasr_model,
        punc_model=c.config.asr.funasr_punc_model,
        speaker_model=c.config.speaker.campp_model,
    )
    return {
        **asdict(status),
        "downloading": c.gpu_model_downloader.downloading,
        "last_error": c.gpu_model_downloader.last_error,
        "stage_message": c.gpu_model_downloader.stage_message,
        "progress": c.gpu_model_downloader.get_progress(),
    }


def _get_container(request: Request) -> AppContainer:
    return request.app.state.container


def _mask_key(key: str) -> str:
    stripped = key.strip()
    if len(stripped) <= 8:
        return "*" * len(stripped)
    return f"{stripped[:4]}...{stripped[-4:]}"


def create_config_router() -> APIRouter:
    router = APIRouter(prefix="/api/config", tags=["config"])

    @router.get("")
    async def get_config(request: Request) -> dict:
        c = _get_container(request)
        profiles_view = {
            name: {
                "provider": p.provider,
                "base_url": p.base_url,
                "model": p.model,
                "temperature": p.temperature,
                "max_tokens": p.max_tokens,
                "has_api_key": bool(p.api_key.strip()),
                "api_key_masked": _mask_key(p.api_key),
            }
            for name, p in c.config.llm.profiles.items()
        }
        return {
            "runtime_mode": c.config.runtime_mode,
            "capabilities": _probe_capabilities(),
            "models": _get_local_models_payload(c),
            "gpu_models": _get_gpu_models_payload(c),
            "gpu_setup": {
                "python_exe": sys.executable,
                "project_root": str(get_bundle_root()),
                "commands_cn": build_gpu_install_commands("cn"),
                "commands_official": build_gpu_install_commands("official"),
            },
            "asr": {
                "provider": c.config.asr.provider,
                "device": c.config.asr.device,
                "language": get_language_preset(c.config.asr.sherpa_language).code,
                "language_presets": list_language_presets(),
                "enable_speech_gate": c.config.asr.enable_speech_gate,
                "silero_vad_threshold": c.config.asr.silero_vad_threshold,
                "sherpa_num_threads": c.config.asr.sherpa_num_threads,
                "funasr_model": c.config.asr.funasr_model,
                "hotwords": c.config.asr.hotwords,
                "openai_base_url": c.config.asr.openai_base_url,
                "openai_model": c.config.asr.openai_model,
                "has_openai_api_key": bool(c.config.asr.openai_api_key.strip()),
            },
            "llm": {
                "active_profile": c.config.llm.active_profile,
                "enable_incremental_summary": c.config.llm.enable_incremental_summary,
                "summary_interval_seconds": c.config.llm.summary_interval_seconds,
                "summary_min_new_turns": c.config.llm.summary_min_new_turns,
                "summary_detail_level": c.config.llm.summary_detail_level,
                "detail_level_presets": [
                    {"code": code, "label": item["label"]}
                    for code, item in DETAIL_PROFILES.items()
                ],
                "profiles": profiles_view,
            },
            "speaker": {
                "enabled": c.config.speaker.enabled,
                "local_multi_speaker": c.config.speaker.local_multi_speaker,
                "cluster_match_threshold": c.config.speaker.cluster_match_threshold,
                "enable_speaker_split": c.config.speaker.enable_speaker_split,
                "sherpa_num_threads": c.config.speaker.sherpa_num_threads,
                "max_embedding_duration_ms": c.config.speaker.max_embedding_duration_ms,
                "local_user_name": c.config.speaker.local_user_name,
                "local_user_role": c.config.speaker.local_user_role,
                "registry_match_threshold": c.config.speaker.registry_match_threshold,
            },
            "audio": {
                "enable_mic": c.config.audio.enable_mic,
                "enable_loopback": c.config.audio.enable_loopback,
            },
            "audio_device_preferences": {
                "mic_device_name": c.config.audio.mic_device_name,
                "loopback_device_name": c.config.audio.loopback_device_name,
            },
            "quick_answer": {
                "role_name": c.config.quick_answer.role_name,
                "role_prompt": c.config.quick_answer.role_prompt,
            },
            "storage": {
                "data_dir": str(get_data_root()),
                "default_data_dir": str(get_default_data_root()),
                "is_custom": get_data_root().resolve() != get_default_data_root().resolve(),
                "db_path": str(c.config.storage.db_path),
                "export_dir": str(c.config.storage.export_dir),
                "models_dir": str(Path(c.config.asr.silero_vad_model).parent),
            },
        }

    @router.get("/llm/{profile_name}/key")
    async def reveal_llm_api_key(profile_name: str, request: Request) -> dict:
        c = _get_container(request)
        profile = c.config.llm.profiles.get(profile_name)
        if profile is None:
            raise HTTPException(status_code=404, detail="配置档位不存在")
        return {
            "profile_name": profile_name,
            "api_key": profile.api_key,
        }

    @router.put("/llm")
    async def update_llm_profile(body: UpdateLLMProfileRequest, request: Request) -> dict:
        c = _get_container(request)
        existing = c.config.llm.profiles.get(body.profile_name)
        resolved_key = body.api_key.strip() or (existing.api_key if existing else "")

        c.config.llm.profiles[body.profile_name] = LLMProfileConfig(
            provider=body.provider,
            base_url=body.base_url.strip(),
            api_key=resolved_key,
            model=body.model.strip(),
            temperature=body.temperature,
            max_tokens=body.max_tokens,
        )
        if body.set_active:
            c.config.llm.active_profile = body.profile_name
        if body.summary_detail_level is not None:
            c.config.llm.summary_detail_level = body.summary_detail_level

        c.reload_runtime_providers()
        c.persist_config()
        return {
            "ok": True,
            "active_profile": c.config.llm.active_profile,
            "summary_detail_level": c.config.llm.summary_detail_level,
        }

    @router.put("/summary")
    async def update_summary_config(body: UpdateSummaryConfigRequest, request: Request) -> dict:
        c = _get_container(request)
        if (
            body.summary_detail_level is None
            and body.enable_incremental_summary is None
            and body.summary_interval_seconds is None
            and body.summary_min_new_turns is None
        ):
            raise HTTPException(status_code=400, detail="请至少提供一项纪要设置参数")
        if body.summary_detail_level is not None:
            c.config.llm.summary_detail_level = body.summary_detail_level
            c.summarizer.set_detail_level(body.summary_detail_level)
        if body.enable_incremental_summary is not None:
            c.config.llm.enable_incremental_summary = body.enable_incremental_summary
        if body.summary_interval_seconds is not None:
            c.config.llm.summary_interval_seconds = body.summary_interval_seconds
        if body.summary_min_new_turns is not None:
            c.config.llm.summary_min_new_turns = body.summary_min_new_turns
        c.persist_config()
        return {
            "ok": True,
            "summary_detail_level": c.config.llm.summary_detail_level,
            "enable_incremental_summary": c.config.llm.enable_incremental_summary,
            "summary_interval_seconds": c.config.llm.summary_interval_seconds,
            "summary_min_new_turns": c.config.llm.summary_min_new_turns,
        }

    @router.post("/llm/models")
    async def fetch_llm_models(body: FetchLLMModelsRequest, request: Request) -> dict:
        c = _get_container(request)
        base_url = body.base_url.strip()
        if not base_url:
            raise HTTPException(status_code=400, detail="请先填写 Base URL")

        existing = c.config.llm.profiles.get(body.profile_name)
        resolved_key = body.api_key.strip() or (existing.api_key if existing else "")
        probe_profile = LLMProfileConfig(
            provider=body.provider,
            base_url=base_url,
            api_key=resolved_key,
            model="",
        )
        provider = create_llm_provider(body.provider, probe_profile)
        try:
            models = await provider.list_models()  # type: ignore[attr-defined]
            return {
                "ok": True,
                "provider": body.provider,
                "models": models,
                "count": len(models),
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except httpx.HTTPStatusError as exc:
            detail_text = ""
            try:
                err_json = exc.response.json()
                if isinstance(err_json, dict):
                    err_obj = err_json.get("error")
                    if isinstance(err_obj, dict) and err_obj.get("message"):
                        detail_text = str(err_obj["message"])
                    elif err_json.get("detail"):
                        detail_text = str(err_json["detail"])
                    elif err_json.get("message"):
                        detail_text = str(err_json["message"])
            except Exception:
                detail_text = ""
            if not detail_text:
                detail_text = (exc.response.text or "").strip()[:200]
            suffix = f": {detail_text}" if detail_text else ""
            raise HTTPException(
                status_code=502,
                detail=f"获取模型列表失败 (HTTP {exc.response.status_code}){suffix}",
            ) from exc
        except httpx.RequestError as exc:
            raise HTTPException(
                status_code=502,
                detail=f"获取模型列表失败，无法连接接口地址: {exc}",
            ) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"获取模型列表失败: {exc}") from exc

    @router.post("/llm/test")
    async def test_llm_connection(request: Request) -> dict:
        c = _get_container(request)
        profile = c.config.get_active_llm_profile()
        try:
            provider = create_llm_provider(profile.provider, profile)
            reply = await provider.complete(
                "You are a healthcheck assistant.",
                "Reply with OK only.",
            )
            return {
                "ok": True,
                "provider": provider.provider_name,
                "model": provider.model_name,
                "reply": reply[:100],
            }
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"API 连通性测试失败: {exc}") from exc

    @router.put("/asr")
    async def update_asr_config(body: UpdateASRConfigRequest, request: Request) -> dict:
        c = _get_container(request)
        if body.provider == "funasr":
            if sys.platform == "darwin":
                raise HTTPException(
                    status_code=400,
                    detail="macOS 平台不支持 FunASR CUDA 独显引擎，请使用 sherpa_onnx 或云端 ASR。",
                )
            caps = _probe_capabilities()
            if not caps.get("funasr_installed"):
                raise HTTPException(
                    status_code=400,
                    detail="尚未安装独显大模型运行环境 (FunASR / PyTorch CUDA)，请先在「独显一键安装向导」中完成安装。",
                )
        if body.provider is not None:
            c.config.asr.provider = body.provider
        if body.device is not None:
            c.config.asr.device = body.device
        if body.language is not None:
            c.config.asr.sherpa_language = get_language_preset(body.language).code
        if body.enable_speech_gate is not None:
            c.config.asr.enable_speech_gate = body.enable_speech_gate
        if body.silero_vad_threshold is not None:
            c.config.asr.silero_vad_threshold = body.silero_vad_threshold
        if body.sherpa_num_threads is not None:
            c.config.asr.sherpa_num_threads = body.sherpa_num_threads
        if body.hotwords is not None:
            c.config.asr.hotwords = body.hotwords
        if body.openai_base_url is not None and body.openai_base_url.strip():
            c.config.asr.openai_base_url = body.openai_base_url.strip()
        if body.openai_api_key.strip():
            c.config.asr.openai_api_key = body.openai_api_key.strip()
        if body.openai_model is not None and body.openai_model.strip():
            c.config.asr.openai_model = body.openai_model.strip()

        c.reload_runtime_providers()
        c.persist_config()
        return {
            "ok": True,
            "provider": c.config.asr.provider,
            "language": c.config.asr.sherpa_language,
            "enable_speech_gate": c.config.asr.enable_speech_gate,
        }

    @router.put("/speaker")
    async def update_speaker_config(body: UpdateSpeakerConfigRequest, request: Request) -> dict:
        c = _get_container(request)
        if body.local_multi_speaker is not None:
            c.config.speaker.local_multi_speaker = body.local_multi_speaker
        if body.registry_match_threshold is not None:
            c.config.speaker.registry_match_threshold = body.registry_match_threshold
        if body.cluster_match_threshold is not None:
            c.config.speaker.cluster_match_threshold = body.cluster_match_threshold
        if body.enable_speaker_split is not None:
            c.config.speaker.enable_speaker_split = body.enable_speaker_split
        if body.sherpa_num_threads is not None:
            c.config.speaker.sherpa_num_threads = body.sherpa_num_threads
        c.reload_runtime_providers()
        c.persist_config()
        return {
            "ok": True,
            "local_multi_speaker": c.config.speaker.local_multi_speaker,
            "registry_match_threshold": c.config.speaker.registry_match_threshold,
            "cluster_match_threshold": c.config.speaker.cluster_match_threshold,
            "enable_speaker_split": c.config.speaker.enable_speaker_split,
            "sherpa_num_threads": c.config.speaker.sherpa_num_threads,
        }

    @router.put("/power")
    async def update_power_profile(body: UpdatePowerProfileRequest, request: Request) -> dict:
        c = _get_container(request)
        c.config.asr.sherpa_num_threads = body.cpu_threads
        c.config.speaker.sherpa_num_threads = body.cpu_threads
        c.reload_runtime_providers()
        c.persist_config()
        return {
            "ok": True,
            "cpu_threads": body.cpu_threads,
        }

    @router.put("/audio")
    async def update_audio_channels(body: UpdateAudioChannelsRequest, request: Request) -> dict:
        c = _get_container(request)
        try:
            result = await c.pipeline.set_audio_channels(
                enable_mic=body.enable_mic,
                enable_loopback=body.enable_loopback,
                mic_device_name=body.mic_device_name,
                loopback_device_name=body.loopback_device_name,
            )
        except (ValueError, RuntimeError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        c.persist_config()
        return {"ok": True, **result}

    @router.get("/voiceprints")
    async def list_voiceprints(request: Request) -> dict:
        c = _get_container(request)
        items = [
            {
                "speaker_id": vp.speaker_id,
                "display_name": vp.display_name,
                "role": vp.role,
                "sample_count": vp.sample_count,
            }
            for vp in c.repo.list_voiceprints()
        ]
        return {"voiceprints": items}

    @router.post("/voiceprints/enroll")
    async def enroll_voiceprint(body: EnrollVoiceprintRequest, request: Request) -> dict:
        c = _get_container(request)
        if c.pipeline.active_session is not None:
            raise HTTPException(status_code=409, detail="请先停止当前会议监听，再录制 3 秒纯净声纹。")
        try:
            samples = await asyncio.to_thread(
                record_default_mic_sample,
                body.duration_seconds,
                c.config.audio.target_sample_rate,
                c.config.audio.mic_device_name,
            )
            profile = c.speaker_manager.enroll_voiceprint(
                display_name=body.display_name,
                role=body.role,
                samples=samples,
                sample_rate=c.config.audio.target_sample_rate,
            )
            return {
                "ok": True,
                "voiceprint": {
                    "speaker_id": profile.speaker_id,
                    "display_name": profile.display_name,
                    "role": profile.role,
                    "sample_count": profile.sample_count,
                },
                "voiced_ms": profile.anchor_duration_ms,
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"声纹录入失败: {exc}") from exc

    @router.post("/voiceprints/import")
    async def import_voiceprint(body: ImportVoiceprintRequest, request: Request) -> dict:
        c = _get_container(request)
        try:
            raw_b64 = body.audio_base64.strip()
            if "," in raw_b64 and raw_b64.lower().startswith("data:"):
                raw_b64 = raw_b64.split(",", 1)[1]
            audio_bytes = base64.b64decode(raw_b64, validate=True)
        except (ValueError, binascii.Error) as exc:
            raise HTTPException(status_code=400, detail="音频文件编码格式无效。") from exc

        try:
            samples = await asyncio.to_thread(
                decode_audio_bytes,
                audio_bytes,
                body.filename,
                c.config.audio.target_sample_rate,
            )
            profile = await asyncio.to_thread(
                c.speaker_manager.enroll_voiceprint,
                body.display_name,
                body.role,
                samples,
                c.config.audio.target_sample_rate,
            )
            return {
                "ok": True,
                "voiceprint": {
                    "speaker_id": profile.speaker_id,
                    "display_name": profile.display_name,
                    "role": profile.role,
                    "sample_count": profile.sample_count,
                },
                "voiced_ms": profile.anchor_duration_ms,
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"声纹导入失败: {exc}") from exc

    @router.delete("/voiceprints/{speaker_id}")
    async def delete_voiceprint(speaker_id: str, request: Request) -> dict:
        c = _get_container(request)
        deleted = c.repo.delete_voiceprint(speaker_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="声纹记录不存在")
        c.speaker_manager.reload_registry()
        return {"ok": True}

    @router.get("/audio-devices")
    async def get_audio_devices(request: Request) -> dict:
        c = _get_container(request)
        try:
            devices = [
                {
                    "index": d.index,
                    "name": d.name,
                    "channels": d.channels,
                    "sample_rate": d.sample_rate,
                    "is_loopback": d.is_loopback,
                }
                for d in list_audio_devices()
            ]
            defaults = get_windows_default_endpoints().to_dict() if sys.platform == "win32" else None
            return {
                "platform": sys.platform,
                "devices": devices,
                "defaults": defaults,
                "selected": {
                    "mic_device_name": c.config.audio.mic_device_name,
                    "loopback_device_name": c.config.audio.loopback_device_name,
                },
                "active_devices": getattr(c.audio_source, "active_devices", {}),
            }
        except Exception as exc:
            return {"platform": sys.platform, "devices": [], "error": str(exc)}

    @router.get("/tmeet")
    async def get_tmeet_status(request: Request) -> dict:
        c = _get_container(request)
        return c.tmeet_bridge.get_auth_status()

    @router.get("/mcp")
    async def get_mcp_info(request: Request) -> dict:
        c = _get_container(request)
        endpoint_path = normalize_mcp_path(c.config.mcp.endpoint_path)
        host = c.config.server.host
        connect_host = "127.0.0.1" if host in ("0.0.0.0", "::", "") else host
        http_url = f"http://{connect_host}:{c.config.server.port}{endpoint_path}"
        frozen = is_frozen()
        project_root = str(get_data_root() if frozen else Path(__file__).resolve().parents[2])
        stdio_args = ["--mcp-stdio"] if frozen else ["-m", "src.mcp_stdio"]
        return {
            "enabled": c.config.mcp.enabled,
            "endpoint_path": endpoint_path,
            "http_url": http_url,
            "auth_required": bool(c.config.mcp.auth_token.strip()),
            "stdio_command": sys.executable,
            "stdio_args": stdio_args,
            "project_root": project_root,
            "tools": [
                {"name": t["name"], "description": t["description"]}
                for t in MeetingMcpService.get_tool_definitions()
            ],
            "resources": MeetingMcpService.get_resource_definitions(),
        }

    @router.get("/runtime-mode")
    async def get_runtime_mode(request: Request) -> dict:
        c = _get_container(request)
        return {
            "runtime_mode": c.config.runtime_mode,
            "capabilities": _probe_capabilities(),
            "gpu_models": _get_gpu_models_payload(c),
        }

    @router.put("/runtime-mode")
    async def set_runtime_mode(body: UpdateRuntimeModeRequest, request: Request) -> dict:
        c = _get_container(request)
        if body.mode == "gpu_large" and sys.platform == "darwin":
            raise HTTPException(
                status_code=400,
                detail="macOS 平台不支持 NVIDIA CUDA 独显模式，请使用「通用无独显模式 (CPU ONNX)」或云端 ASR。",
            )
        caps = _probe_capabilities()
        if body.mode == "gpu_large" and not caps["funasr_installed"]:
            raise HTTPException(
                status_code=400,
                detail="当前环境未安装独立显卡大模型依赖 (funasr + torch cu128)，请先安装 GPU 依赖或改用「通用无独显模式」。",
            )
        c.apply_runtime_mode(body.mode)
        c.persist_config()
        return {
            "ok": True,
            "runtime_mode": c.config.runtime_mode,
            "asr_provider": c.config.asr.provider,
            "speaker_backend": c.config.speaker.backend,
            "capabilities": caps,
        }

    @router.get("/models/status")
    async def get_models_status(request: Request) -> dict:
        c = _get_container(request)
        return _get_local_models_payload(c)

    @router.post("/models/download")
    async def download_models(request: Request, background_tasks: BackgroundTasks) -> dict:
        c = _get_container(request)
        if c.model_downloader.downloading:
            return {
                "started": False,
                "downloading": True,
                "message": "模型正在下载中，请稍候。",
                "progress": c.model_downloader.get_progress(),
            }
        background_tasks.add_task(
            c.model_downloader.download_missing,
            c.config.asr.sherpa_model_dir,
            c.config.speaker.sherpa_speaker_model,
            c.config.asr.silero_vad_model,
        )
        return {
            "started": True,
            "downloading": True,
            "message": "已开始后台下载离线 ONNX 模型。",
            "progress": c.model_downloader.get_progress(),
        }

    @router.get("/gpu/install-script")
    async def download_gpu_install_script(
        mirror: Literal["cn", "official"] = "cn",
        download_models: bool = True,
    ) -> Response:
        if sys.platform == "darwin":
            raise HTTPException(
                status_code=400,
                detail="macOS 平台无 NVIDIA CUDA 环境，不支持 install_gpu.bat，请使用通用 CPU ONNX 或云端 ASR。",
            )
        if is_frozen():
            raise HTTPException(
                status_code=400,
                detail="桌面安装包版本仅支持通用无独显模式 (CPU) 与云端 ASR；如需本机 CUDA 独显大模型，请使用源码 Conda 环境运行 install_gpu.bat。",
            )
        project_root = Path(__file__).resolve().parents[2]
        script = build_gpu_install_script(
            python_exe=sys.executable,
            project_root=project_root,
            mirror=mirror,
            download_models=download_models,
        )
        return Response(
            content=script.encode("utf-8"),
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": 'attachment; filename="install_gpu.bat"',
                "Cache-Control": "no-cache, must-revalidate",
            },
        )

    @router.get("/gpu/models/status")
    async def get_gpu_models_status(request: Request) -> dict:
        c = _get_container(request)
        return _get_gpu_models_payload(c)

    @router.post("/gpu/models/download")
    async def download_gpu_models(request: Request, background_tasks: BackgroundTasks) -> dict:
        c = _get_container(request)
        caps = _probe_capabilities()
        if not caps.get("funasr_installed"):
            raise HTTPException(
                status_code=400,
                detail="请先运行 install_gpu.bat 安装 PyTorch CUDA 与 FunASR 依赖，再下载独显大模型权重。",
            )
        if c.gpu_model_downloader.downloading:
            return {
                "started": False,
                "downloading": True,
                "message": c.gpu_model_downloader.stage_message or "独显大模型正在下载中，请稍候。",
                "progress": c.gpu_model_downloader.get_progress(),
            }
        use_managed = caps.get("gpu_runtime_mode") == "managed_runtime"
        cache_dir = _resolve_active_gpu_cache_dir() if use_managed else None
        loader_fn = run_managed_precache if use_managed else None
        background_tasks.add_task(
            c.gpu_model_downloader.download_models,
            c.config.asr.funasr_model,
            c.config.asr.funasr_punc_model,
            c.config.speaker.campp_model,
            cache_dir,
            loader_fn,
        )
        return {
            "started": True,
            "downloading": True,
            "message": "已开始后台下载独显大模型权重 (Paraformer-zh + ct-punc + CAM++)。",
            "progress": c.gpu_model_downloader.get_progress(),
        }

    @router.post("/storage/browse")
    async def browse_storage_directory(
        body: BrowseDirectoryRequest,
        request: Request,
    ) -> dict:
        c = _get_container(request)
        initial = body.initial_dir.strip() or str(get_data_root())
        try:
            selected = await asyncio.to_thread(_open_windows_folder_dialog, initial)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc)) from exc
        if not selected:
            return {"cancelled": True, "path": ""}
        return {"cancelled": False, "path": selected, "current_data_dir": str(get_data_root())}

    @router.put("/storage")
    async def update_storage_location(
        body: UpdateStorageLocationRequest,
        request: Request,
    ) -> dict:
        if os.getenv(ENV_DATA_DIR, "").strip():
            raise HTTPException(
                status_code=400,
                detail="当前运行环境通过环境变量 TXHY_DATA_DIR 锁定了数据目录，无法在界面修改。",
            )

        c = _get_container(request)
        if c.pipeline.active_session is not None:
            raise HTTPException(status_code=409, detail="请先停止当前会议监听，再切换数据存储位置。")
        if c.quick_answer_listener.is_listening:
            raise HTTPException(status_code=409, detail="请先停止「AI 快速回答」监听，再切换数据存储位置。")
        if c.qa_voice_recorder.is_recording:
            raise HTTPException(status_code=409, detail="请先结束语音提问录音，再切换数据存储位置。")
        if c.model_downloader.downloading or c.gpu_model_downloader.downloading:
            raise HTTPException(status_code=409, detail="模型正在后台下载中，请等待下载完成后再切换数据存储位置。")
        if c.gpu_runtime_installer.installing:
            raise HTTPException(status_code=409, detail="独显运行模块正在安装中，请等待安装完成后再切换数据存储位置。")

        source_dir = get_data_root().resolve()
        default_dir = get_default_data_root().resolve()
        target_dir = (
            default_dir
            if body.reset_to_default or not body.data_dir.strip()
            else Path(body.data_dir.strip()).expanduser().resolve()
        )

        try:
            validated_target = validate_target_directory(
                source_dir,
                target_dir,
                migrate_existing=body.migrate_existing,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        cfg_file = resolve_config_path(c.config_path)
        if cfg_file.exists():
            c.persist_config()

        previous_custom = load_custom_data_dir()
        c.repo.close()

        try:
            migration = migrate_data_directory(
                source_dir,
                validated_target,
                migrate_existing=body.migrate_existing,
            )
            save_custom_data_dir(None if validated_target == default_dir else validated_target)
            new_container = c.rebuild_for_data_directory()
            request.app.state.container = new_container
        except ValueError as exc:
            save_custom_data_dir(previous_custom)
            request.app.state.container = c.rebuild_for_data_directory()
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            save_custom_data_dir(previous_custom)
            request.app.state.container = c.rebuild_for_data_directory()
            raise HTTPException(status_code=500, detail=f"切换数据存储目录失败: {exc}") from exc

        return {
            "ok": True,
            "data_dir": str(get_data_root()),
            "default_data_dir": str(default_dir),
            "is_custom": get_data_root().resolve() != default_dir,
            "migrated_existing": migration.migrated_existing,
            "copied_files": migration.copied_files,
            "copied_bytes": migration.copied_bytes,
            "source_dir": migration.source_dir,
        }

    return router
