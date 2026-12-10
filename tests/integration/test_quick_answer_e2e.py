"""Targeted integration tests for AI Quick Answer remote listening and SSE streaming."""

from __future__ import annotations

from pathlib import Path
from typing import AsyncIterator, Callable

from fastapi.testclient import TestClient
import numpy as np

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.api.container import AppContainer
from src.api.server import create_app
from src.core.quick_answer import QuickAnswerListener
from src.core.speech_gate import SileroSpeechGate
from src.shared.config import ASRConfig, AppConfig, AudioConfig, LLMConfig, LLMProfileConfig, SpeakerConfig, StorageConfig
from src.shared.models import AudioChannel, AudioChunk, MeetingSession, MeetingStatus, TranscriptTurn


class _FakeDualAudioSource:
    def __init__(self) -> None:
        self.callback: Callable[[AudioChunk], None] | None = None
        self.started = False

    def start(self, on_chunk: Callable[[AudioChunk], None]) -> None:
        self.callback = on_chunk
        self.started = True

    def stop(self) -> None:
        self.started = False


class _FakeRemoteASREngine:
    def transcribe(self, samples: np.ndarray, sample_rate: int) -> str:
        return "What is our Q4 deployment deadline?"


class _FakeQuickAnswerLLM:
    def __init__(self) -> None:
        self.prompts: list[tuple[str, str]] = []

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return "mock-qa-gpt"

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        return "OK"

    async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        self.prompts.append((system_prompt, user_prompt))
        if "【当前会议背景" in user_prompt:
            yield "> **译文**：Q4 部署截止时间是什么时候？\n\n"
            yield "结合会议结论：我们已确认本周五完成最终上线。"
        else:
            yield "> **译文**：我们 Q4 的部署截止时间是什么时候？\n\n"
            yield "**推荐回复文案**：预计本周五完成上线部署，目前按计划推进中。"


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


def test_quick_answer_standalone_remote_listening_and_stream(tmp_path: Path) -> None:
    """Standalone remote listener ignores local mic, emits WS transcript, and streams quick answers."""
    cfg = AppConfig(
        storage=StorageConfig(db_path=str(tmp_path / "qa_tab.db"), export_dir=str(tmp_path / "exports")),
        audio=AudioConfig(vad_min_speech_ms=200, vad_silence_ms=200, vad_energy_threshold=0.01),
        asr=ASRConfig(enable_speech_gate=False),
        speaker=SpeakerConfig(enabled=False),
        llm=LLMConfig(
            active_profile="openai_default",
            profiles={"openai_default": LLMProfileConfig(api_key="sk-mock")},
        ),
    )
    fake_meeting_src = _FakeDualAudioSource()
    fake_loopback_src = _FakeDualAudioSource()
    fake_llm = _FakeQuickAnswerLLM()

    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=fake_meeting_src,
        asr_engine=_FakeRemoteASREngine(),
        llm_provider=fake_llm,
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )
    container.quick_answer_listener = QuickAnswerListener(
        config=cfg,
        asr_engine=container.asr_engine,
        event_bus=container.event_bus,
        pipeline=container.pipeline,
        speech_gate=container.speech_gate,
        loopback_source_factory=lambda _acfg: fake_loopback_src,
    )
    app = create_app(container=container)

    with TestClient(app) as client:
        with client.websocket_connect("/ws/events") as ws:
            start_resp = client.post("/api/quick-answer/start")
            assert start_resp.status_code == 200
            assert start_resp.json()["listening"] is True
            assert start_resp.json()["mode"] == "standalone_stream"
            assert fake_loopback_src.started is True

            assert fake_loopback_src.callback is not None
            # Local mic chunks must be ignored by QuickAnswerListener.
            fake_loopback_src.callback(_voiced_chunk(AudioChannel.LOCAL_MIC, 0))
            fake_loopback_src.callback(_silence_chunk(AudioChannel.LOCAL_MIC, 200))

            # Remote loopback speech + silence triggers VAD -> ASR -> quick_answer.transcript.
            fake_loopback_src.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 400))
            fake_loopback_src.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 600))
            fake_loopback_src.callback(_silence_chunk(AudioChannel.REMOTE_LOOPBACK, 800))

            recognized_text = ""
            for _ in range(10):
                evt = ws.receive_json()
                if evt["topic"] == "quick_answer.transcript":
                    recognized_text = evt["payload"]["text"]
                    break
            assert recognized_text == "What is our Q4 deployment deadline?"

            stop_resp = client.post("/api/quick-answer/stop")
            assert stop_resp.status_code == 200
            assert stop_resp.json()["listening"] is False
            assert fake_loopback_src.started is False

        # General quick answer stream without any meeting context
        stream_general = client.post(
            "/api/quick-answer/stream",
            json={
                "question": "What is our Q4 deployment deadline?",
                "include_meeting_context": False,
                "response_style": "concise",
            },
        )
        assert stream_general.status_code == 200
        assert "推荐回复文案" in stream_general.text
        assert "【当前会议背景" not in fake_llm.prompts[-1][1]

        # Seed a meeting and verify optional meeting context injection
        repo = container.repo
        assert isinstance(repo, SqliteStorageRepo)
        repo.create_meeting(
            MeetingSession(
                meeting_id="mtg_ctx_1",
                title="上线排期同步",
                status=MeetingStatus.ENDED,
                started_at="2026-12-09T09:00:00Z",
            )
        )
        repo.save_turn(
            TranscriptTurn(
                turn_id="t_ctx_1",
                meeting_id="mtg_ctx_1",
                channel=AudioChannel.REMOTE_LOOPBACK,
                speaker_id="s1",
                speaker_name="张工",
                speaker_role="后端",
                text="我们已确认本周五完成最终上线。",
                start_ms=1000,
                end_ms=3000,
            )
        )

        stream_with_ctx = client.post(
            "/api/quick-answer/stream",
            json={
                "question": "What is our Q4 deployment deadline?",
                "meeting_id": "mtg_ctx_1",
                "include_meeting_context": True,
                "source_kind": "turns",
                "response_style": "detailed",
            },
        )
        assert stream_with_ctx.status_code == 200
        assert "结合会议结论" in stream_with_ctx.text
        assert "【当前会议背景（上线排期同步" in fake_llm.prompts[-1][1]
        assert "【用户设定的当前角色定位" not in fake_llm.prompts[-1][0]

        # Save user-defined quick-answer role & verify persistence + prompt injection
        put_role = client.put(
            "/api/quick-answer/config",
            json={
                "role_name": "资深前端工程师（面试模式）",
                "role_prompt": "我有5年React与TypeScript经验，请用第一人称实战口吻作答。",
            },
        )
        assert put_role.status_code == 200
        assert put_role.json()["role_name"] == "资深前端工程师（面试模式）"

        cfg_resp = client.get("/api/config")
        assert cfg_resp.status_code == 200
        assert cfg_resp.json()["quick_answer"] == {
            "role_name": "资深前端工程师（面试模式）",
            "role_prompt": "我有5年React与TypeScript经验，请用第一人称实战口吻作答。",
        }
        assert "资深前端工程师（面试模式）" in (tmp_path / "config.yaml").read_text(encoding="utf-8")

        stream_with_role = client.post(
            "/api/quick-answer/stream",
            json={
                "question": "前端事件委托是什么？",
                "include_meeting_context": False,
                "response_style": "concise",
            },
        )
        assert stream_with_role.status_code == 200
        assert "【用户设定的当前角色定位" in fake_llm.prompts[-1][0]
        assert "资深前端工程师（面试模式）" in fake_llm.prompts[-1][0]
        assert "5年React与TypeScript经验" in fake_llm.prompts[-1][0]

        # Reset back to default generic assistant
        reset_role = client.put(
            "/api/quick-answer/config",
            json={"role_name": "", "role_prompt": ""},
        )
        assert reset_role.status_code == 200
        stream_reset = client.post(
            "/api/quick-answer/stream",
            json={
                "question": "前端事件委托是什么？",
                "include_meeting_context": False,
                "response_style": "concise",
            },
        )
        assert stream_reset.status_code == 200
        assert "【用户设定的当前角色定位" not in fake_llm.prompts[-1][0]


def test_quick_answer_pipeline_tap_coexists_with_voice_qa(tmp_path: Path) -> None:
    """When a meeting is live, QuickAnswerListener taps remote chunks without clobbering QaVoiceRecorder."""
    cfg = AppConfig(
        storage=StorageConfig(db_path=str(tmp_path / "qa_tap.db"), export_dir=str(tmp_path / "exports")),
        audio=AudioConfig(vad_min_speech_ms=200, vad_silence_ms=200, vad_energy_threshold=0.01),
        asr=ASRConfig(enable_speech_gate=False),
        speaker=SpeakerConfig(enabled=False),
    )
    fake_meeting_src = _FakeDualAudioSource()
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=fake_meeting_src,
        asr_engine=_FakeRemoteASREngine(),
        llm_provider=_FakeQuickAnswerLLM(),
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )
    app = create_app(container=container)

    with TestClient(app) as client:
        assert client.post("/api/meetings/start", json={"title": "并发测试"}).status_code == 200
        # Start single-shot voice Q&A tap AND continuous Quick Answer tap concurrently.
        v_start = client.post("/api/qa/voice/start", json={"channel": "remote_loopback"})
        assert v_start.status_code == 200
        assert v_start.json()["mode"] == "pipeline_tap"

        qa_start = client.post("/api/quick-answer/start")
        assert qa_start.status_code == 200
        assert qa_start.json()["mode"] == "pipeline_tap"

        with client.websocket_connect("/ws/events") as ws:
            assert fake_meeting_src.callback is not None
            fake_meeting_src.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 0))
            fake_meeting_src.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 200))
            fake_meeting_src.callback(_silence_chunk(AudioChannel.REMOTE_LOOPBACK, 400))

            got_qa_transcript = False
            for _ in range(10):
                evt = ws.receive_json()
                if evt["topic"] == "quick_answer.transcript":
                    got_qa_transcript = True
                    break
            assert got_qa_transcript is True

        v_stop = client.post("/api/qa/voice/stop")
        assert v_stop.status_code == 200
        assert v_stop.json()["text"] == "What is our Q4 deployment deadline?"

        assert client.post("/api/quick-answer/stop").status_code == 200
        assert client.post("/api/meetings/stop", json={}).status_code == 200
