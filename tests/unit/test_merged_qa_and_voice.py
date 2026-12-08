"""Unit tests for cross-meeting merged Q&A context builder and QA voice recorder."""

from __future__ import annotations

from pathlib import Path
from typing import Callable
import numpy as np

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.core.meeting_pipeline import MeetingPipeline
from src.core.merged_qa import build_merged_summaries
from src.core.qa_voice_recorder import QaVoiceRecorder
from src.core.speaker_manager import SpeakerManager
from src.core.speech_gate import SileroSpeechGate
from src.core.summarizer import MeetingSummarizer
from src.core.vad_segmenter import DualChannelVadSegmenter
from src.shared.config import AppConfig, SpeakerConfig
from src.shared.event_bus import EventBus
from src.shared.models import (
    AudioChannel,
    AudioChunk,
    MeetingSession,
    MeetingStatus,
    MeetingSummary,
    TranscriptTurn,
)


class _DummyAudioSource:
    def __init__(self) -> None:
        self.on_chunk: Callable[[AudioChunk], None] | None = None

    def start(self, on_chunk: Callable[[AudioChunk], None]) -> None:
        self.on_chunk = on_chunk

    def stop(self) -> None:
        self.on_chunk = None


class _DummyASR:
    def transcribe(self, samples: np.ndarray, sample_rate: int) -> str:
        return "轨交二号线的告警凭证目前怎么处理？"


class _DummyLLM:
    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return "mock"

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        return ""

    async def stream_complete(self, system_prompt: str, user_prompt: str):
        yield "ok"


def test_build_merged_summaries_prioritizes_final_and_tracks_skipped(tmp_path: Path) -> None:
    repo = SqliteStorageRepo(tmp_path / "merged.db")
    repo.initialize()
    try:
        repo.create_meeting(
            MeetingSession("m1", "轨交2-上午", MeetingStatus.ENDED, "2026-12-08T09:00:00Z", "2026-12-08T10:00:00Z")
        )
        repo.save_summary(MeetingSummary("m1", True, "## 增量旧版", "m", "openai", 10))
        repo.save_summary(MeetingSummary("m1", False, "## 完整纪要结论\n完成联调", "m", "openai", 20))

        repo.create_meeting(
            MeetingSession("m2", "轨交2-下午", MeetingStatus.ENDED, "2026-12-08T14:00:00Z", "2026-12-08T15:00:00Z")
        )
        repo.save_summary(MeetingSummary("m2", True, "## 增量纪要\n补充告警凭证逻辑", "m", "openai", 15))

        repo.create_meeting(
            MeetingSession("m3", "仅有逐字稿会议", MeetingStatus.ENDED, "2026-12-08T15:30:00Z", "2026-12-08T15:45:00Z")
        )
        repo.save_turn(
            TranscriptTurn(
                turn_id="t_m3_1",
                meeting_id="m3",
                channel=AudioChannel.REMOTE_LOOPBACK,
                speaker_id="rem_1",
                speaker_name="发言人 1",
                speaker_role="",
                text="请确认轨交二期上线窗口。",
                start_ms=0,
                end_ms=1000,
            )
        )

        repo.create_meeting(
            MeetingSession("m4", "空白会议", MeetingStatus.ENDED, "2026-12-08T16:00:00Z", "2026-12-08T16:05:00Z")
        )

        res = build_merged_summaries(repo, ["m1", "m2", "m1", "m3", "m4"], prefer_kind="auto")
        assert len(res.sources) == 3
        assert res.sources[0].summary_kind == "final"
        assert res.sources[0].available_kinds == ["final", "incremental"]
        assert res.sources[1].summary_kind == "incremental"
        assert res.sources[2].summary_kind == "transcript"
        assert len(res.skipped) == 1
        assert res.skipped[0]["meeting_id"] == "m4"
        assert "完整纪要结论" in res.merged_markdown
        assert "补充告警凭证逻辑" in res.merged_markdown
        assert "请确认轨交二期上线窗口" in res.merged_markdown

        # Switching dual-summary m1 to incremental via source_overrides
        res_override = build_merged_summaries(
            repo,
            ["m1", "m2"],
            prefer_kind="auto",
            source_overrides={"m1": "incremental"},
        )
        assert res_override.sources[0].summary_kind == "incremental"
        assert "增量旧版" in res_override.merged_markdown
    finally:
        repo.close()


async def test_qa_voice_recorder_tap_captures_remote_and_transcribes(tmp_path: Path) -> None:
    repo = SqliteStorageRepo(tmp_path / "tap.db")
    repo.initialize()
    cfg = AppConfig()
    src = _DummyAudioSource()
    bus = EventBus()
    vad = DualChannelVadSegmenter(cfg.audio)
    asr = _DummyASR()
    spk = SpeakerManager(SpeakerConfig(enabled=False), None, repo)
    summarizer = MeetingSummarizer(_DummyLLM(), repo)
    pipeline = MeetingPipeline(
        config=cfg,
        audio_source=src,
        vad=vad,
        asr_engine=asr,
        speaker_manager=spk,
        summarizer=summarizer,
        repo=repo,
        event_bus=bus,
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )

    try:
        await pipeline.start_meeting("远程提问测试")
        recorder = QaVoiceRecorder(target_sample_rate=16000)
        info = recorder.start(pipeline=pipeline, channel=AudioChannel.REMOTE_LOOPBACK)
        assert info["mode"] == "pipeline_tap"

        assert src.on_chunk is not None
        # Local mic chunk must be ignored when recording remote_loopback question
        src.on_chunk(
            AudioChunk(
                channel=AudioChannel.LOCAL_MIC,
                samples=np.full(4000, 0.2, dtype=np.float32),
                sample_rate=16000,
                timestamp_ms=0,
                rms_energy=0.2,
            )
        )
        # Remote chunk (400ms > 250ms minimum)
        src.on_chunk(
            AudioChunk(
                channel=AudioChannel.REMOTE_LOOPBACK,
                samples=np.full(6400, 0.2, dtype=np.float32),
                sample_rate=16000,
                timestamp_ms=200,
                rms_energy=0.2,
            )
        )

        result = recorder.stop_and_transcribe(asr_engine=asr, speech_gate=None)
        assert result["text"] == "轨交二号线的告警凭证目前怎么处理？"
        assert result["duration_ms"] >= 400
    finally:
        await pipeline.stop_meeting()
        repo.close()
