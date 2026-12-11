"""Targeted tests for final incremental summary on stop and enable_incremental_summary toggle."""

from __future__ import annotations

from pathlib import Path
from typing import AsyncIterator, Callable

from fastapi.testclient import TestClient
import numpy as np
import pytest

from src.api.container import AppContainer
from src.api.server import create_app
from src.core.speech_gate import SileroSpeechGate
from src.shared.config import (
    ASRConfig,
    AppConfig,
    AudioConfig,
    LLMConfig,
    LLMProfileConfig,
    SpeakerConfig,
    StorageConfig,
)
from src.shared.models import AudioChannel, AudioChunk


class _FakeAudioSource:
    def __init__(self) -> None:
        self.callback: Callable[[AudioChunk], None] | None = None
        self.started = False

    def start(self, on_chunk: Callable[[AudioChunk], None]) -> None:
        self.callback = on_chunk
        self.started = True

    def stop(self) -> None:
        self.started = False


class _FakeASREngine:
    def __init__(self) -> None:
        self._count = 0

    def transcribe(self, samples: np.ndarray, sample_rate: int) -> str:
        self._count += 1
        return f"第 {self._count} 条有效发言：确认今日上线节点。"


class _FakeEmbeddingEngine:
    def extract_embedding(self, samples: np.ndarray, sample_rate: int):
        vec = np.zeros(8, dtype=np.float32)
        vec[0] = 1.0
        return vec


class _CountingLLMProvider:
    def __init__(self, *, fail_incremental: bool = False) -> None:
        self.complete_calls: list[tuple[str, str]] = []
        self.fail_incremental = fail_incremental

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return "mock-inc-gpt"

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        self.complete_calls.append((system_prompt, user_prompt))
        if self.fail_incremental and "本时段新增会议对话" in user_prompt:
            raise RuntimeError("mock llm timeout")
        if "本时段新增会议对话" in user_prompt:
            return "- **新增核心结论**：确认今日上线节点与回归检查。"
        return "## 1. 会议概览\n完整会议纪要正文。"

    async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        yield "完整纪要流式输出。"


def _voiced_chunk(channel: AudioChannel, ts_ms: int) -> AudioChunk:
    return AudioChunk(
        channel=channel,
        samples=np.full(3200, 0.2, dtype=np.float32),
        sample_rate=16000,
        timestamp_ms=ts_ms,
        rms_energy=0.2,
    )


def _silence_chunk(channel: AudioChannel, ts_ms: int) -> AudioChunk:
    return AudioChunk(
        channel=channel,
        samples=np.zeros(3200, dtype=np.float32),
        sample_rate=16000,
        timestamp_ms=ts_ms,
        rms_energy=0.0,
    )


def _build_test_app(
    tmp_path: Path,
    llm_provider: _CountingLLMProvider,
    *,
    api_key: str = "sk-mock",
    enable_incremental_summary: bool = True,
):
    cfg = AppConfig(
        storage=StorageConfig(
            db_path=str(tmp_path / "inc_toggle.db"),
            export_dir=str(tmp_path / "exports"),
        ),
        audio=AudioConfig(
            vad_min_speech_ms=200,
            vad_silence_ms=200,
            vad_energy_threshold=0.01,
        ),
        asr=ASRConfig(enable_speech_gate=False),
        speaker=SpeakerConfig(enabled=True, min_embedding_duration_ms=200),
        llm=LLMConfig(
            active_profile="openai_default",
            enable_incremental_summary=enable_incremental_summary,
            summary_interval_seconds=3600,
            summary_min_new_turns=99,
            profiles={"openai_default": LLMProfileConfig(api_key=api_key)},
        ),
    )
    fake_audio = _FakeAudioSource()
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=fake_audio,
        asr_engine=_FakeASREngine(),
        embedding_engine=_FakeEmbeddingEngine(),
        llm_provider=llm_provider,
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )
    return create_app(container=container), fake_audio


def test_stop_runs_final_incremental_summary_by_default(tmp_path: Path) -> None:
    """Stopping a meeting generates one last incremental summary for uncovered turns and archives it."""
    llm = _CountingLLMProvider()
    app, fake_audio = _build_test_app(tmp_path, llm)

    with TestClient(app) as client:
        cfg_resp = client.get("/api/config").json()
        assert cfg_resp["llm"]["enable_incremental_summary"] is True

        start_resp = client.post("/api/meetings/start", json={"title": "收尾增量测试"})
        assert start_resp.status_code == 200
        meeting_id = start_resp.json()["meeting"]["meeting_id"]

        assert fake_audio.callback is not None
        fake_audio.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 0))
        fake_audio.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 200))
        fake_audio.callback(_silence_chunk(AudioChannel.REMOTE_LOOPBACK, 400))

        stop_resp = client.post("/api/meetings/stop", json={"meeting_id": meeting_id})
        assert stop_resp.status_code == 200
        stop_body = stop_resp.json()
        assert stop_body["turn_count"] == 1
        assert stop_body["incremental_summary_count"] == 1
        assert len(llm.complete_calls) == 1

        detail = client.get(f"/api/meetings/{meeting_id}").json()
        inc = detail["latest_incremental_summary"]
        assert inc is not None
        assert inc["turn_count_covered"] == 1
        assert "确认今日上线节点与回归检查" in inc["content_markdown"]

        archive_text = Path(stop_body["archive_path"]).read_text(encoding="utf-8")
        assert "## 实时增量纪要" in archive_text
        assert "确认今日上线节点与回归检查" in archive_text

        # Calling incremental summarize again with no new turns incurs 0 extra LLM calls.
        repeat_resp = client.post(f"/api/meetings/{meeting_id}/summarize", json={"incremental": True})
        assert repeat_resp.status_code == 200
        assert len(llm.complete_calls) == 1


def test_incremental_toggle_off_blocks_stop_and_manual_generation(tmp_path: Path) -> None:
    """When enable_incremental_summary is False, stop and manual incremental calls skip/reject generation."""
    llm = _CountingLLMProvider()
    app, fake_audio = _build_test_app(tmp_path, llm)

    with TestClient(app) as client:
        toggle_off = client.put("/api/config/summary", json={"enable_incremental_summary": False})
        assert toggle_off.status_code == 200
        assert toggle_off.json()["enable_incremental_summary"] is False
        assert client.get("/api/config").json()["llm"]["enable_incremental_summary"] is False

        start_resp = client.post("/api/meetings/start", json={"title": "关闭增量测试"})
        assert start_resp.status_code == 200
        meeting_id = start_resp.json()["meeting"]["meeting_id"]

        assert fake_audio.callback is not None
        fake_audio.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 0))
        fake_audio.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 200))
        fake_audio.callback(_silence_chunk(AudioChannel.REMOTE_LOOPBACK, 400))

        stop_resp = client.post("/api/meetings/stop", json={"meeting_id": meeting_id})
        assert stop_resp.status_code == 200
        assert stop_resp.json()["turn_count"] == 1
        assert stop_resp.json()["incremental_summary_count"] == 0
        assert len(llm.complete_calls) == 0

        # Manual incremental endpoint is rejected with 400 when disabled.
        blocked_inc = client.post(f"/api/meetings/{meeting_id}/summarize", json={"incremental": True})
        assert blocked_inc.status_code == 400
        assert len(llm.complete_calls) == 0

        # Final full summary still works normally when incremental toggle is off.
        final_resp = client.post(f"/api/meetings/{meeting_id}/summarize", json={"incremental": False})
        assert final_resp.status_code == 200
        assert final_resp.json()["summary"]["is_incremental"] is False
        assert len(llm.complete_calls) == 4  # 4 sectioned passes

        # Re-enabling restores manual and stop incremental generation.
        toggle_on = client.put("/api/config/summary", json={"enable_incremental_summary": True})
        assert toggle_on.status_code == 200
        assert toggle_on.json()["enable_incremental_summary"] is True

        allowed_inc = client.post(f"/api/meetings/{meeting_id}/summarize", json={"incremental": True})
        assert allowed_inc.status_code == 200
        assert allowed_inc.json()["summary"]["is_incremental"] is True


def test_stop_final_incremental_failure_does_not_block_session_end(tmp_path: Path) -> None:
    """An LLM exception during stop-time incremental generation still ends the meeting cleanly."""
    llm = _CountingLLMProvider(fail_incremental=True)
    app, fake_audio = _build_test_app(tmp_path, llm)

    with TestClient(app) as client:
        start_resp = client.post("/api/meetings/start", json={"title": "异常兜底测试"})
        assert start_resp.status_code == 200
        meeting_id = start_resp.json()["meeting"]["meeting_id"]

        assert fake_audio.callback is not None
        fake_audio.callback(_voiced_chunk(AudioChannel.LOCAL_MIC, 0))
        fake_audio.callback(_voiced_chunk(AudioChannel.LOCAL_MIC, 200))
        fake_audio.callback(_silence_chunk(AudioChannel.LOCAL_MIC, 400))

        stop_resp = client.post("/api/meetings/stop", json={"meeting_id": meeting_id})
        assert stop_resp.status_code == 200
        assert stop_resp.json()["meeting"]["status"] == "ended"
        assert stop_resp.json()["incremental_summary_count"] == 0
        assert fake_audio.started is False


def test_incremental_trigger_defaults_and_config_api(tmp_path: Path) -> None:
    """Default min turns is 12 and interval is 90s; GET/PUT /api/config/summary validates and persists."""
    default_llm = LLMConfig()
    assert default_llm.summary_min_new_turns == 12
    assert default_llm.summary_interval_seconds == 90

    llm = _CountingLLMProvider()
    cfg = AppConfig(
        storage=StorageConfig(
            db_path=str(tmp_path / "cfg_api.db"),
            export_dir=str(tmp_path / "exports"),
        ),
        asr=ASRConfig(enable_speech_gate=False),
        speaker=SpeakerConfig(enabled=True, min_embedding_duration_ms=200),
        llm=LLMConfig(profiles={"openai_default": LLMProfileConfig(api_key="sk-mock")}),
    )
    cfg_path = tmp_path / "config.yaml"
    container = AppContainer.create(
        config=cfg,
        config_path=cfg_path,
        audio_source=_FakeAudioSource(),
        asr_engine=_FakeASREngine(),
        embedding_engine=_FakeEmbeddingEngine(),
        llm_provider=llm,
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )
    app = create_app(container=container)

    with TestClient(app) as client:
        init_cfg = client.get("/api/config").json()
        assert init_cfg["llm"]["summary_min_new_turns"] == 12
        assert init_cfg["llm"]["summary_interval_seconds"] == 90

        empty_resp = client.put("/api/config/summary", json={})
        assert empty_resp.status_code == 400

        bad_turns = client.put("/api/config/summary", json={"summary_min_new_turns": 0})
        assert bad_turns.status_code == 422

        bad_interval = client.put("/api/config/summary", json={"summary_interval_seconds": 10})
        assert bad_interval.status_code == 422

        update_resp = client.put(
            "/api/config/summary",
            json={"summary_min_new_turns": 15, "summary_interval_seconds": 120},
        )
        assert update_resp.status_code == 200
        body = update_resp.json()
        assert body["summary_min_new_turns"] == 15
        assert body["summary_interval_seconds"] == 120

        refreshed = client.get("/api/config").json()
        assert refreshed["llm"]["summary_min_new_turns"] == 15
        assert refreshed["llm"]["summary_interval_seconds"] == 120

        saved_yaml = cfg_path.read_text(encoding="utf-8")
        assert "summary_min_new_turns: 15" in saved_yaml
        assert "summary_interval_seconds: 120" in saved_yaml


def test_auto_summary_loop_respects_min_turns_and_hot_reloads(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """_auto_summary_loop checks both interval & min_turns dynamically per tick."""
    import asyncio
    from src.core import meeting_pipeline as mp_mod
    from src.shared.models import MeetingSession, MeetingStatus, TranscriptTurn

    llm = _CountingLLMProvider()
    cfg = AppConfig(
        storage=StorageConfig(
            db_path=str(tmp_path / "loop_test.db"),
            export_dir=str(tmp_path / "exports"),
        ),
        asr=ASRConfig(enable_speech_gate=False),
        speaker=SpeakerConfig(enabled=True, min_embedding_duration_ms=200),
        llm=LLMConfig(
            enable_incremental_summary=True,
            summary_interval_seconds=90,
            summary_min_new_turns=12,
            profiles={"openai_default": LLMProfileConfig(api_key="sk-mock")},
        ),
    )
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=_FakeAudioSource(),
        asr_engine=_FakeASREngine(),
        embedding_engine=_FakeEmbeddingEngine(),
        llm_provider=llm,
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )
    pipeline = container.pipeline
    session = MeetingSession(
        meeting_id="mtg_loop_1",
        title="定时增量门槛测试",
        status=MeetingStatus.RUNNING,
        started_at="2026-12-11T15:00:00Z",
    )
    container.repo.create_meeting(session)
    for idx in range(11):
        container.repo.save_turn(
            TranscriptTurn(
                turn_id=f"turn_{idx}",
                meeting_id=session.meeting_id,
                channel=AudioChannel.REMOTE_LOOPBACK,
                speaker_id="spk_1",
                speaker_name="参会人",
                speaker_role="团队成员",
                text=f"第 {idx + 1} 条测试发言，讨论增量触发阈值。",
                start_ms=idx * 1000,
                end_ms=idx * 1000 + 500,
            )
        )

    pipeline._active_session = session
    pipeline._last_summary_time = 0.0
    pipeline._turns_since_last_summary = 11

    fake_now = {"t": 100.0}
    tick = {"n": 0}
    monkeypatch.setattr(mp_mod.time, "monotonic", lambda: fake_now["t"])

    async def _fake_sleep(_seconds: float) -> None:
        tick["n"] += 1
        if tick["n"] == 1:
            # Tick 1: elapsed=100 >= 90, turns=11 < 12 -> should NOT trigger.
            return
        if tick["n"] == 2:
            assert len(llm.complete_calls) == 0
            # Tick 2: hot-update min_new_turns down to 10 -> should trigger immediately.
            cfg.llm.summary_min_new_turns = 10
            return
        if tick["n"] == 3:
            assert len(llm.complete_calls) == 1
            assert pipeline._turns_since_last_summary == 0
            # Stop loop cleanly.
            pipeline._active_session = None
            return
        raise asyncio.CancelledError

    monkeypatch.setattr(mp_mod.asyncio, "sleep", _fake_sleep)
    asyncio.run(pipeline._auto_summary_loop(session.meeting_id))
    assert len(llm.complete_calls) == 1
    container.repo.close()
