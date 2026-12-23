"""Dependency injection container wiring core engines, adapters, and storage."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import importlib.util
import logging
from pathlib import Path
from typing import Coroutine, Optional

from src.adapters.asr_funasr import FunASREngine
from src.adapters.asr_openai import OpenAICompatibleASREngine
from src.adapters.asr_sherpa import SherpaOnnxASREngine
from src.adapters.gpu_worker_client import (
    GpuWorkerManager,
    RemoteCamPlusPlusEngine,
    RemoteFunASREngine,
)
from src.adapters.speaker_campp import CamPlusPlusEmbeddingEngine
from src.adapters.speaker_sherpa import SherpaOnnxEmbeddingEngine
from src.adapters.sqlite_repo import SqliteStorageRepo
from src.adapters.tmeet_bridge import TmeetBridge
from src.core.audio_capture import create_audio_source
from src.core.incremental_summarizer import IncrementalPromptConfig
from src.core.mcp_service import MeetingMcpService
from src.core.meeting_exporter import save_meeting_archive
from src.core.meeting_pipeline import MeetingPipeline
from src.core.qa_voice_recorder import QaVoiceRecorder
from src.core.quick_answer import QuickAnswerListener
from src.core.speaker_manager import SpeakerManager
from src.core.speaker_splitter import SpeakerChangeSplitter
from src.core.speech_gate import SileroSpeechGate
from src.core.summarizer import MeetingSummarizer, create_llm_provider
from src.core.turn_audio_store import TurnAudioStore
from src.core.vad_segmenter import DualChannelVadSegmenter
from src.shared.config import AppConfig, load_config, save_config
from src.shared.event_bus import EventBus
from src.shared.interfaces import (
    ASREngine,
    AudioSource,
    LLMProvider,
    SpeakerEmbeddingEngine,
    StorageRepo,
)
from src.shared.gpu_installer import GpuModelDownloadManager
from src.shared.gpu_runtime_installer import GpuRuntimeInstaller, inspect_gpu_runtime
from src.shared.model_manager import ModelDownloadManager
from src.shared.paths import is_frozen


def _should_use_managed_gpu_worker() -> bool:
    """Return True when FunASR should run inside the external managed GPU runtime."""
    if not is_frozen() and importlib.util.find_spec("funasr") is not None:
        return False
    return inspect_gpu_runtime().installed


def build_asr_engine(
    config: AppConfig,
    worker_manager: Optional[GpuWorkerManager] = None,
) -> ASREngine:
    """Create configured ASR adapter."""
    if config.asr.provider == "openai":
        return OpenAICompatibleASREngine(config.asr)
    if config.asr.provider == "funasr":
        if worker_manager is not None and _should_use_managed_gpu_worker():
            return RemoteFunASREngine(config.asr, worker_manager)
        return FunASREngine(config.asr)
    return SherpaOnnxASREngine(config.asr)


def build_embedding_engine(
    config: AppConfig,
    worker_manager: Optional[GpuWorkerManager] = None,
) -> Optional[SpeakerEmbeddingEngine]:
    """Create configured speaker embedding engine."""
    if not config.speaker.enabled:
        return None
    if config.speaker.backend == "funasr":
        if worker_manager is not None and _should_use_managed_gpu_worker():
            return RemoteCamPlusPlusEngine(config.speaker, worker_manager)
        return CamPlusPlusEmbeddingEngine(config.speaker)
    return SherpaOnnxEmbeddingEngine(config.speaker)


def build_llm_provider(config: AppConfig) -> LLMProvider:
    """Create configured LLM adapter from active profile."""
    profile = config.get_active_llm_profile()
    return create_llm_provider(profile.provider, profile)


def build_speech_gate(config: AppConfig) -> SileroSpeechGate:
    """Create Silero VAD neural speech gate that drops system notification chimes."""
    return SileroSpeechGate(
        model_path=config.asr.silero_vad_model,
        threshold=config.asr.silero_vad_threshold,
        enabled=config.asr.enable_speech_gate,
    )


def build_speaker_splitter(
    config: AppConfig,
    embedding_engine: Optional[SpeakerEmbeddingEngine],
    speech_gate: Optional[SileroSpeechGate],
) -> SpeakerChangeSplitter:
    """Create sub-segment speaker-change splitter for fast multi-speaker transitions."""
    return SpeakerChangeSplitter(
        embedding_engine=embedding_engine,
        speech_gate=speech_gate,
        change_threshold=config.speaker.speaker_change_threshold,
        enabled=config.speaker.enable_speaker_split,
    )


@dataclass
class AppContainer:
    """Holds instantiated singletons for the FastAPI application."""

    config: AppConfig
    config_path: Optional[Path]
    repo: StorageRepo
    event_bus: EventBus
    audio_source: AudioSource
    vad: DualChannelVadSegmenter
    asr_engine: ASREngine
    embedding_engine: Optional[SpeakerEmbeddingEngine]
    speaker_manager: SpeakerManager
    speech_gate: Optional[SileroSpeechGate]
    speaker_splitter: Optional[SpeakerChangeSplitter]
    summarizer: MeetingSummarizer
    mcp_service: MeetingMcpService
    pipeline: MeetingPipeline
    qa_voice_recorder: QaVoiceRecorder
    quick_answer_listener: QuickAnswerListener
    tmeet_bridge: TmeetBridge
    model_downloader: ModelDownloadManager
    gpu_model_downloader: GpuModelDownloadManager = field(default_factory=GpuModelDownloadManager)
    gpu_runtime_installer: GpuRuntimeInstaller = field(default_factory=GpuRuntimeInstaller)
    gpu_worker_manager: GpuWorkerManager = field(default_factory=GpuWorkerManager)
    turn_audio_store: Optional[TurnAudioStore] = None
    _background_tasks: set[asyncio.Task] = field(default_factory=set, repr=False)

    @classmethod
    def create(
        cls,
        config: Optional[AppConfig] = None,
        config_path: Optional[Path] = None,
        repo: Optional[StorageRepo] = None,
        audio_source: Optional[AudioSource] = None,
        asr_engine: Optional[ASREngine] = None,
        embedding_engine: Optional[SpeakerEmbeddingEngine] = None,
        llm_provider: Optional[LLMProvider] = None,
        speech_gate: Optional[SileroSpeechGate] = None,
        event_bus: Optional[EventBus] = None,
    ) -> "AppContainer":
        """Build full dependency graph, allowing test doubles to be injected cleanly."""
        cfg = config or load_config(config_path)
        storage = repo or SqliteStorageRepo(cfg.storage.db_path)
        storage.initialize()
        if hasattr(storage, "close_stale_running_meetings"):
            stale_sessions = storage.close_stale_running_meetings(
                datetime.now(timezone.utc).isoformat()
            )
            for stale in stale_sessions:
                turns = storage.list_turns(stale.meeting_id)
                summaries = storage.list_summaries(stale.meeting_id)
                if turns or summaries:
                    save_meeting_archive(cfg.storage.export_dir, stale, turns, summaries)

        bus = event_bus or EventBus()
        src = audio_source or create_audio_source(cfg.audio)
        vad = DualChannelVadSegmenter(cfg.audio)
        worker_mgr = GpuWorkerManager()
        asr = asr_engine or build_asr_engine(cfg, worker_manager=worker_mgr)
        emb = (
            embedding_engine
            if embedding_engine is not None
            else build_embedding_engine(cfg, worker_manager=worker_mgr)
        )
        gate = speech_gate if speech_gate is not None else build_speech_gate(cfg)
        spk_mgr = SpeakerManager(cfg.speaker, emb, storage, speech_gate=gate)
        splitter = build_speaker_splitter(cfg, emb, gate)
        llm = llm_provider or build_llm_provider(cfg)
        summarizer = MeetingSummarizer(
            llm,
            storage,
            default_detail_level=cfg.llm.summary_detail_level,
            incremental_config=IncrementalPromptConfig.from_llm_config(cfg.llm),
        )
        turn_audio_store = TurnAudioStore(cfg.storage)
        if cfg.storage.audio_retention_days > 0:
            try:
                cleaned = turn_audio_store.cleanup(older_than_days=cfg.storage.audio_retention_days)
                clear_paths = getattr(storage, "clear_turn_audio_by_rel_paths", None)
                if callable(clear_paths):
                    clear_paths(list(cleaned.get("cleared_rel_paths", [])))
                if cleaned.get("deleted_files"):
                    logging.getLogger(__name__).info(
                        "Auto-cleaned %s expired turn audio clips (%s bytes)",
                        cleaned["deleted_files"],
                        cleaned["freed_bytes"],
                    )
            except Exception:
                logging.getLogger(__name__).warning(
                    "Startup turn audio retention cleanup failed", exc_info=True
                )

        pipeline = MeetingPipeline(
            config=cfg,
            audio_source=src,
            vad=vad,
            asr_engine=asr,
            speaker_manager=spk_mgr,
            summarizer=summarizer,
            repo=storage,
            event_bus=bus,
            speech_gate=gate,
            speaker_splitter=splitter,
            turn_audio_store=turn_audio_store,
        )
        mcp_service = MeetingMcpService(
            repo=storage,
            summarizer=summarizer,
            export_dir=cfg.storage.export_dir,
            active_session_getter=lambda: pipeline.active_session,
            summary_updated_publisher=lambda payload: bus.publish("summary.updated", payload),
        )
        qa_voice_recorder = QaVoiceRecorder(
            target_sample_rate=cfg.audio.target_sample_rate,
            audio_config=cfg.audio,
        )
        quick_answer_listener = QuickAnswerListener(
            config=cfg,
            asr_engine=asr,
            event_bus=bus,
            pipeline=pipeline,
            speech_gate=gate,
        )
        return cls(
            config=cfg,
            config_path=config_path,
            repo=storage,
            event_bus=bus,
            audio_source=src,
            vad=vad,
            asr_engine=asr,
            embedding_engine=emb,
            speaker_manager=spk_mgr,
            speech_gate=gate,
            speaker_splitter=splitter,
            summarizer=summarizer,
            mcp_service=mcp_service,
            pipeline=pipeline,
            qa_voice_recorder=qa_voice_recorder,
            quick_answer_listener=quick_answer_listener,
            tmeet_bridge=TmeetBridge(),
            model_downloader=ModelDownloadManager(),
            gpu_model_downloader=GpuModelDownloadManager(),
            gpu_runtime_installer=GpuRuntimeInstaller(),
            gpu_worker_manager=worker_mgr,
            turn_audio_store=turn_audio_store,
        )

    def apply_runtime_mode(self, mode: str) -> None:
        """Switch between universal CPU ONNX mode ('light_cpu') and GPU large model ('gpu_large')."""
        if mode == "gpu_large":
            self.config.runtime_mode = "gpu_large"
            self.config.asr.provider = "funasr"
            self.config.asr.device = "cuda:0"
            self.config.speaker.backend = "funasr"
            self.config.speaker.device = "cuda:0"
        else:
            self.config.runtime_mode = "light_cpu"
            self.config.asr.provider = "sherpa_onnx"
            self.config.asr.device = "cpu"
            self.config.speaker.backend = "sherpa_onnx"
            self.config.speaker.device = "cpu"
            self.gpu_worker_manager.stop()
        self.reload_runtime_providers()

    def reload_runtime_providers(self) -> None:
        """Refresh LLM, ASR, and speaker embedding adapters after config edits."""
        new_llm = build_llm_provider(self.config)
        self.summarizer.set_llm_provider(new_llm)
        self.summarizer.set_detail_level(self.config.llm.summary_detail_level)
        self.summarizer.set_incremental_config(
            IncrementalPromptConfig.from_llm_config(self.config.llm)
        )
        new_asr = build_asr_engine(self.config, worker_manager=self.gpu_worker_manager)
        self.asr_engine = new_asr
        self.pipeline.set_asr_engine(new_asr)
        self.quick_answer_listener.set_asr_engine(new_asr)
        new_emb = build_embedding_engine(self.config, worker_manager=self.gpu_worker_manager)
        self.embedding_engine = new_emb
        self.speaker_manager.set_embedding_engine(new_emb)
        new_gate = build_speech_gate(self.config)
        self.speech_gate = new_gate
        self.speaker_manager.set_speech_gate(new_gate)
        self.pipeline.set_speech_gate(new_gate)
        self.quick_answer_listener.set_speech_gate(new_gate)
        new_splitter = build_speaker_splitter(self.config, new_emb, new_gate)
        self.speaker_splitter = new_splitter
        self.pipeline.set_speaker_splitter(new_splitter)

    def persist_config(self) -> Path:
        return save_config(self.config, self.config_path)

    def spawn_background_task(self, coro: Coroutine) -> asyncio.Task:
        """Track an async background task so it is cleanly cancelled on container shutdown."""
        task = asyncio.create_task(coro)
        self._background_tasks.add(task)
        task.add_done_callback(self._background_tasks.discard)
        return task

    async def shutdown(self) -> None:
        """Stop active meeting pipeline, cancel background tasks, and close DB connections."""
        if self.qa_voice_recorder.is_recording:
            try:
                self.qa_voice_recorder.cancel()
            except Exception:
                pass
        if self._background_tasks:
            pending = list(self._background_tasks)
            for task in pending:
                task.cancel()
            await asyncio.gather(*pending, return_exceptions=True)
            self._background_tasks.clear()
        if self.quick_answer_listener.is_listening:
            try:
                await self.quick_answer_listener.stop()
            except Exception:
                pass
        if self.pipeline.active_session is not None:
            await self.pipeline.stop_meeting()
        self.gpu_runtime_installer.cancel()
        self.gpu_worker_manager.stop()
        self.repo.close()

    def rebuild_for_data_directory(self) -> "AppContainer":
        """Create a fresh AppContainer bound to the newly configured data root, keeping EventBus."""
        self.gpu_worker_manager.stop()
        return AppContainer.create(
            config_path=self.config_path,
            event_bus=self.event_bus,
        )
