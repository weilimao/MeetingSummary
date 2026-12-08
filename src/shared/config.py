"""Strongly-typed application configuration loader with environment variable overrides."""

from __future__ import annotations

from pathlib import Path
from typing import Literal, Optional
import os
from pydantic import BaseModel, Field
import yaml


class ServerConfig(BaseModel):
    host: str = "127.0.0.1"
    port: int = 8765
    cors_origins: list[str] = Field(
        default_factory=lambda: ["http://127.0.0.1:8765", "http://localhost:8765"]
    )


class StorageConfig(BaseModel):
    db_path: str = "data/meetings.db"
    export_dir: str = "data/exports"


class AudioConfig(BaseModel):
    target_sample_rate: int = 16000
    channels: int = 1
    chunk_ms: int = 200
    enable_mic: bool = True
    enable_loopback: bool = True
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
    registry_match_threshold: float = 0.58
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
    summary_interval_seconds: int = 90
    summary_min_new_turns: int = 4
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


class AppConfig(BaseModel):
    """Root application configuration."""

    server: ServerConfig = Field(default_factory=ServerConfig)
    runtime_mode: Literal["light_cpu", "gpu_large"] = "light_cpu"
    storage: StorageConfig = Field(default_factory=StorageConfig)
    audio: AudioConfig = Field(default_factory=AudioConfig)
    asr: ASRConfig = Field(default_factory=ASRConfig)
    speaker: SpeakerConfig = Field(default_factory=SpeakerConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)

    def get_active_llm_profile(self) -> LLMProfileConfig:
        """Return currently selected LLM profile, falling back to first available."""
        if self.llm.active_profile in self.llm.profiles:
            return self.llm.profiles[self.llm.active_profile]
        return next(iter(self.llm.profiles.values()))


def load_config(config_path: Optional[str | Path] = None) -> AppConfig:
    """Load configuration from YAML file if present, with env overrides."""
    raw: dict = {}
    resolved = Path(config_path) if config_path is not None else Path(os.getenv("TXHY_CONFIG_PATH", "config.yaml"))
    if resolved.exists():
        with resolved.open("r", encoding="utf-8") as fh:
            loaded = yaml.safe_load(fh)
            if isinstance(loaded, dict):
                raw = loaded

    cfg = AppConfig.model_validate(raw)

    # Allow environment variables to inject sensitive keys without editing files.
    if env_asr_key := os.getenv("TXHY_ASR_API_KEY"):
        cfg.asr.openai_api_key = env_asr_key
    if env_openai_key := os.getenv("TXHY_OPENAI_API_KEY"):
        if "openai_default" in cfg.llm.profiles:
            cfg.llm.profiles["openai_default"].api_key = env_openai_key
    if env_anthropic_key := os.getenv("TXHY_ANTHROPIC_API_KEY"):
        if "anthropic_default" in cfg.llm.profiles:
            cfg.llm.profiles["anthropic_default"].api_key = env_anthropic_key
    return cfg


def save_config(cfg: AppConfig, config_path: Optional[str | Path] = None) -> Path:
    """Persist runtime configuration changes back to YAML."""
    resolved = Path(config_path) if config_path is not None else Path(os.getenv("TXHY_CONFIG_PATH", "config.yaml"))
    resolved.parent.mkdir(parents=True, exist_ok=True)
    with resolved.open("w", encoding="utf-8") as fh:
        yaml.safe_dump(cfg.model_dump(mode="json"), fh, allow_unicode=True, sort_keys=False)
    return resolved
