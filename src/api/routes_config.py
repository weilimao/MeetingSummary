"""REST endpoints for AI API profiles, voiceprint registry, audio devices, and tmeet."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
import importlib.util
from typing import Literal, Optional
from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from pydantic import BaseModel, Field

from src.api.container import AppContainer
from src.core.audio_capture import list_wasapi_devices, record_default_mic_sample
from src.core.summarizer import create_llm_provider
from src.core.summary_sections import DETAIL_PROFILES
from src.shared.config import LLMProfileConfig
from src.shared.languages import get_language_preset, list_language_presets
from src.shared.model_manager import inspect_local_models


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


class UpdateSummaryConfigRequest(BaseModel):
    summary_detail_level: Literal["compact", "standard", "detailed", "exhaustive"]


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
    cluster_match_threshold: Optional[float] = Field(default=None, ge=0.42, le=0.85)
    enable_speaker_split: Optional[bool] = None
    sherpa_num_threads: Optional[int] = Field(default=None, ge=1, le=8)


class UpdateAudioChannelsRequest(BaseModel):
    enable_mic: Optional[bool] = None
    enable_loopback: Optional[bool] = None


class EnrollVoiceprintRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=64)
    role: str = Field(default="团队成员", max_length=64)
    duration_seconds: float = Field(default=3.0, ge=1.5, le=6.0)


def _probe_capabilities() -> dict:
    has_sherpa = importlib.util.find_spec("sherpa_onnx") is not None
    has_funasr = importlib.util.find_spec("funasr") is not None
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
    return {
        "sherpa_onnx_installed": has_sherpa,
        "funasr_installed": has_funasr,
        "torch_installed": has_torch,
        "cuda_available": cuda_available,
        "gpu_name": gpu_name,
        "gpu_large_ready": has_funasr and has_torch and cuda_available,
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
            "models": asdict(
                inspect_local_models(
                    c.config.asr.sherpa_model_dir,
                    c.config.speaker.sherpa_speaker_model,
                    c.config.asr.silero_vad_model,
                )
            ),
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
                "summary_interval_seconds": c.config.llm.summary_interval_seconds,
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
        c.config.llm.summary_detail_level = body.summary_detail_level
        c.summarizer.set_detail_level(body.summary_detail_level)
        c.persist_config()
        return {"ok": True, "summary_detail_level": c.config.llm.summary_detail_level}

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
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"声纹录入失败: {exc}") from exc

    @router.delete("/voiceprints/{speaker_id}")
    async def delete_voiceprint(speaker_id: str, request: Request) -> dict:
        c = _get_container(request)
        deleted = c.repo.delete_voiceprint(speaker_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="声纹记录不存在")
        c.speaker_manager.reload_registry()
        return {"ok": True}

    @router.get("/audio-devices")
    async def get_audio_devices() -> dict:
        try:
            devices = [
                {
                    "index": d.index,
                    "name": d.name,
                    "channels": d.channels,
                    "sample_rate": d.sample_rate,
                    "is_loopback": d.is_loopback,
                }
                for d in list_wasapi_devices()
            ]
            return {"devices": devices}
        except Exception as exc:
            return {"devices": [], "error": str(exc)}

    @router.get("/tmeet")
    async def get_tmeet_status(request: Request) -> dict:
        c = _get_container(request)
        return c.tmeet_bridge.get_auth_status()

    @router.get("/runtime-mode")
    async def get_runtime_mode(request: Request) -> dict:
        c = _get_container(request)
        return {
            "runtime_mode": c.config.runtime_mode,
            "capabilities": _probe_capabilities(),
        }

    @router.put("/runtime-mode")
    async def set_runtime_mode(body: UpdateRuntimeModeRequest, request: Request) -> dict:
        c = _get_container(request)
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
        status = inspect_local_models(
            c.config.asr.sherpa_model_dir,
            c.config.speaker.sherpa_speaker_model,
            c.config.asr.silero_vad_model,
        )
        return {
            **asdict(status),
            "downloading": c.model_downloader.downloading,
            "last_error": c.model_downloader.last_error,
        }

    @router.post("/models/download")
    async def download_models(request: Request, background_tasks: BackgroundTasks) -> dict:
        c = _get_container(request)
        if c.model_downloader.downloading:
            return {"started": False, "downloading": True, "message": "模型正在下载中，请稍候。"}
        background_tasks.add_task(
            c.model_downloader.download_missing,
            c.config.asr.sherpa_model_dir,
            c.config.speaker.sherpa_speaker_model,
            c.config.asr.silero_vad_model,
        )
        return {"started": True, "downloading": True, "message": "已开始后台下载离线 ONNX 模型。"}

    return router
