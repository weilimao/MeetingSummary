"""Strongly-typed application configuration loader with environment variable overrides."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional
import os
from pydantic import BaseModel, Field
import yaml

from src.shared.paths import (
    ensure_user_config_file,
    get_data_root,
    is_isolated_data_mode,
    resolve_config_path,
    resolve_data_path,
    to_portable_data_path,
)


class ServerConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8765
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:8765", "http://localhost:8765"]
    )


class McpConfig(BaseModel):
    enabled: bool = True
    endpoint_path: str = "/mcp"
    auth_token: str = ""


AudioBitratePreset = Literal["standard_32k", "compact_24k"]


class StorageConfig(BaseModel):
    db_path: str = "data/meetings.db"
    export_dir: str = "data/exports"
    audio_dir: str = "data/audio"
    enable_turn_audio: bool = False
    audio_bitrate_preset: AudioBitratePreset = "standard_32k"
    audio_retention_days: int = Field(default=0, ge=0, le=3650)


class AudioConfig(BaseModel):
    target_sample_rate: int = 16000
    channels: int = 1
    chunk_ms: int = 200
    enable_mic: bool = True
    enable_loopback: bool = True
    mic_device_name: str = ""
    loopback_device_name: str = ""
    echo_suppression_ratio: float = 0.85
    vad_min_speech_ms: int = 400
    vad_max_speech_ms: int = 15000
    vad_silence_ms: int = 350
    vad_energy_threshold: float = 0.002


class ASRConfig(BaseModel):
    provider: Literal["sherpa_onnx", "funasr", "openai"] = "sherpa_onnx"
    device: str = "cpu"
    sherpa_model_dir: str = "models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
    sherpa_language: str = "zh_en"
    sherpa_num_threads: int = 1
    enable_speech_gate: bool = True
    silero_vad_model: str = "models/silero_vad.onnx"
    silero_vad_threshold: float = 0.35
    funasr_model: str = "paraformer-zh"
    funasr_vad_model: str = "fsmn-vad"
    funasr_punc_model: str = "ct-punc"
    hotwords: str = ""
    openai_base_url: str = "https://api.siliconflow.cn/v1"
    openai_api_key: str = ""
    openai_model: str = "FunAudioLLM/SenseVoiceSmall"


class SpeakerConfig(BaseModel):
    enabled: bool = True
    backend: Literal["sherpa_onnx", "funasr"] = "sherpa_onnx"
    device: str = "cpu"
    sherpa_speaker_model: str = "models/3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx"
    sherpa_num_threads: int = 1
    campp_model: str = "iic/speech_campplus_sv_zh-cn_16k-common"
    registry_match_threshold: float = 0.55
    cluster_match_threshold: float = 0.54
    pending_confirm_threshold: float = 0.42
    speaker_change_threshold: float = 0.45
    enable_speaker_split: bool = True
    min_embedding_duration_ms: int = 350
    max_embedding_duration_ms: int = 3500
    new_speaker_min_duration_ms: int = 1200
    local_multi_speaker: bool = True
    local_user_name: str = "我"
    local_user_role: str = "本地参会人"


class LLMProfileConfig(BaseModel):
    provider: Literal["openai", "anthropic"] = "openai"
    base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    model: str = "gpt-4o-mini"
    temperature: float = 0.2
    max_tokens: int = 4096


class LLMConfig(BaseModel):
    active_profile: str = "openai_default"
    enable_incremental_summary: bool = True
    summary_interval_seconds: int = 90
    summary_min_new_turns: int = 12
    summary_detail_level: Literal["compact", "standard", "detailed", "exhaustive"] = "detailed"
    incremental_overlap_turns: int = 4
    incremental_context_max_chars: int = 3000
    incremental_max_batch_turns: int = 80
    incremental_max_batch_chars: int = 8000
    profiles: dict[str, LLMProfileConfig] = Field(
        default_factory=lambda: {
            "openai_default": LLMProfileConfig(
                provider="openai",
                base_url="https://api.openai.com/v1",
                model="gpt-4o-mini",
            ),
            "anthropic_default": LLMProfileConfig(
                provider="anthropic",
                base_url="https://api.anthropic.com",
                model="claude-3-5-sonnet-latest",
            ),
        }
    )


class QuickAnswerConfig(BaseModel):
    """User-customizable role persona & instructions for AI Quick Answer."""

    role_name: str = Field(default="", max_length=64)
    role_prompt: str = Field(default="", max_length=1000)


class AppConfig(BaseModel):
    """Root application configuration."""

    server: ServerConfig = Field(default_factory=ServerConfig)
    mcp: McpConfig = Field(default_factory=McpConfig)
    runtime_mode: Literal["light_cpu", "gpu_large"] = "light_cpu"
    storage: StorageConfig = Field(default_factory=StorageConfig)
    audio: AudioConfig = Field(default_factory=AudioConfig)
    asr: ASRConfig = Field(default_factory=ASRConfig)
    speaker: SpeakerConfig = Field(default_factory=SpeakerConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    quick_answer: QuickAnswerConfig = Field(default_factory=QuickAnswerConfig)

    def get_active_llm_profile(self) -> LLMProfileConfig:
        """Return currently selected LLM profile, falling back to first available."""
        if self.llm.active_profile in self.llm.profiles:
            return self.llm.profiles[self.llm.active_profile]
        return next(iter(self.llm.profiles.values()))


def normalize_config_paths(cfg: AppConfig, data_root: Optional[Path] = None) -> AppConfig:
    """Resolve relative storage and local model paths against the writable data root in desktop mode."""
    if not is_isolated_data_mode() and data_root is None:
        return cfg
    root = data_root if data_root is not None else get_data_root()
    cfg.storage.db_path = str(resolve_data_path(cfg.storage.db_path, root))
    cfg.storage.export_dir = str(resolve_data_path(cfg.storage.export_dir, root))
    cfg.storage.audio_dir = str(resolve_data_path(cfg.storage.audio_dir, root))
    cfg.asr.sherpa_model_dir = str(resolve_data_path(cfg.asr.sherpa_model_dir, root))
    cfg.asr.silero_vad_model = str(resolve_data_path(cfg.asr.silero_vad_model, root))
    cfg.speaker.sherpa_speaker_model = str(resolve_data_path(cfg.speaker.sherpa_speaker_model, root))
    return cfg


def load_config(config_path: Optional[str | Path] = None) -> AppConfig:
    """Load configuration from YAML file if present, with env overrides."""
    raw: dict = {}
    resolved = resolve_config_path(config_path)
    if config_path is None:
        ensure_user_config_file(resolved)
    if resolved.exists():
        with resolved.open("r", encoding="utf-8") as fh:
            loaded = yaml.safe_load(fh)
            if isinstance(loaded, dict):
                raw = loaded

    cfg = AppConfig.model_validate(raw)
    normalize_config_paths(cfg)

    # Allow environment variables to inject sensitive keys without editing files.
    if env_asr_key := os.getenv("TXHY_ASR_API_KEY"):
        cfg.asr.openai_api_key = env_asr_key
    if env_openai_key := os.getenv("TXHY_OPENAI_API_KEY"):
        if "openai_default" in cfg.llm.profiles:
            cfg.llm.profiles["openai_default"].api_key = env_openai_key
    if env_anthropic_key := os.getenv("TXHY_ANTHROPIC_API_KEY"):
        if "anthropic_default" in cfg.llm.profiles:
            cfg.llm.profiles["anthropic_default"].api_key = env_anthropic_key
    if env_mcp_token := os.getenv("TXHY_MCP_AUTH_TOKEN"):
        cfg.mcp.auth_token = env_mcp_token
    return cfg


def save_config(cfg: AppConfig, config_path: Optional[str | Path] = None) -> Path:
    """Persist runtime configuration changes back to YAML using portable relative data paths."""
    resolved = resolve_config_path(config_path)
    resolved.parent.mkdir(parents=True, exist_ok=True)
    payload = cfg.model_dump(mode="json")
    if is_isolated_data_mode():
        root = get_data_root()
        storage = payload.get("storage")
        if isinstance(storage, dict):
            for key in ("db_path", "export_dir", "audio_dir"):
                if storage.get(key):
                    storage[key] = to_portable_data_path(storage[key], root)
        asr = payload.get("asr")
        if isinstance(asr, dict):
            for key in ("sherpa_model_dir", "silero_vad_model"):
                if asr.get(key):
                    asr[key] = to_portable_data_path(asr[key], root)
        speaker = payload.get("speaker")
        if isinstance(speaker, dict) and speaker.get("sherpa_speaker_model"):
            speaker["sherpa_speaker_model"] = to_portable_data_path(
                speaker["sherpa_speaker_model"], root
            )
    with resolved.open("w", encoding="utf-8") as fh:
        yaml.safe_dump(payload, fh, allow_unicode=True, sort_keys=False)
    return resolved
