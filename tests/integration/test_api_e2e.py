"""End-to-end API and business flow test with isolated mocks and clean teardown."""

from __future__ import annotations

from pathlib import Path
from typing import AsyncIterator, Callable
from fastapi.testclient import TestClient
import numpy as np
import pytest

from src.api.container import AppContainer
from src.api.server import create_app
from src.core.speech_gate import SileroSpeechGate
from src.shared.config import ASRConfig, AppConfig, AudioConfig, LLMConfig, LLMProfileConfig, SpeakerConfig, StorageConfig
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
    def transcribe(self, samples: np.ndarray, sample_rate: int) -> str:
        tag = float(samples[0])
        if tag > 0.7:
            return "后端接口预计周三联调完成。"
        return "收到，前端周四开始接入。"


class _FakeEmbeddingEngine:
    def extract_embedding(self, samples: np.ndarray, sample_rate: int):
        vec = np.zeros(8, dtype=np.float32)
        vec[0] = 1.0 if float(samples[0]) > 0.7 else 0.0
        vec[1] = 0.0 if float(samples[0]) > 0.7 else 1.0
        return vec


class _FakeLLMProvider:
    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return "mock-gpt"

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        assert "张工(后端)" in user_prompt
        return "## 1. 会议概览\n确认了前后端联调排期。\n\n## 2. 待办\n- 张工(后端): 周三前完成接口"

    async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        yield "张工表示周三前"
        yield "完成联调。"


def _voiced_chunk(channel: AudioChannel, tag: float, ts_ms: int) -> AudioChunk:
    samples = np.full(3200, 0.2, dtype=np.float32)  # 200ms @ 16kHz
    samples[0] = tag
    return AudioChunk(
        channel=channel,
        samples=samples,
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


def test_meeting_lifecycle_and_summary(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Exercise start -> dual audio ingest -> rename speaker -> summarize -> export -> stop."""
    cfg = AppConfig(
        storage=StorageConfig(
            db_path=str(tmp_path / "e2e.db"),
            export_dir=str(tmp_path / "exports"),
        ),
        audio=AudioConfig(
            vad_min_speech_ms=200,
            vad_silence_ms=200,
            vad_energy_threshold=0.01,
        ),
        asr=ASRConfig(enable_speech_gate=False),
        speaker=SpeakerConfig(
            enabled=True,
            min_embedding_duration_ms=200,
            local_user_name="我",
            local_user_role="前端",
        ),
        llm=LLMConfig(
            active_profile="openai_default",
            profiles={"openai_default": LLMProfileConfig(api_key="sk-mock")},
        ),
    )
    fake_audio = _FakeAudioSource()
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=fake_audio,
        asr_engine=_FakeASREngine(),
        embedding_engine=_FakeEmbeddingEngine(),
        llm_provider=_FakeLLMProvider(),
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )
    app = create_app(container=container)

    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}

        start_resp = client.post("/api/meetings/start", json={"title": "周会同步"})
        assert start_resp.status_code == 200
        meeting_id = start_resp.json()["meeting"]["meeting_id"]
        assert fake_audio.started is True

        # Inject remote speaker speech + silence, then local mic speech + silence
        assert fake_audio.callback is not None
        fake_audio.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 0.9, 0))
        fake_audio.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 0.9, 200))
        fake_audio.callback(_silence_chunk(AudioChannel.REMOTE_LOOPBACK, 400))

        fake_audio.callback(_voiced_chunk(AudioChannel.LOCAL_MIC, 0.2, 600))
        fake_audio.callback(_voiced_chunk(AudioChannel.LOCAL_MIC, 0.2, 800))
        fake_audio.callback(_silence_chunk(AudioChannel.LOCAL_MIC, 1000))

        # Stop flushes worker queue, saves updated title, and writes Markdown archive
        stop_resp = client.post("/api/meetings/stop", json={"title": "周会同步-已保存终版"})
        assert stop_resp.status_code == 200
        stop_body = stop_resp.json()
        assert stop_body["saved"] is True
        assert stop_body["turn_count"] == 2
        assert stop_body["meeting"]["title"] == "周会同步-已保存终版"
        assert stop_body["archive_path"] is not None
        assert Path(stop_body["archive_path"]).exists()
        assert fake_audio.started is False

        detail = client.get(f"/api/meetings/{meeting_id}").json()
        assert detail["meeting"]["title"] == "周会同步-已保存终版"
        turns = detail["turns"]
        assert len(turns) == 2
        remote_turn = next(t for t in turns if t["channel"] == "remote_loopback")
        assert remote_turn["speaker_name"] == "发言人 1"

        # Rename remote speaker to 张工(后端) and save voiceprint
        rename_resp = client.post(
            f"/api/meetings/{meeting_id}/speakers/rename",
            json={
                "speaker_id": remote_turn["speaker_id"],
                "display_name": "张工",
                "role": "后端",
                "persist_voiceprint": True,
            },
        )
        assert rename_resp.status_code == 200

        # Generate both incremental summary and final summary independently
        inc_resp = client.post(f"/api/meetings/{meeting_id}/summarize", json={"incremental": True})
        assert inc_resp.status_code == 200
        assert inc_resp.json()["summary"]["is_incremental"] is True
        assert "### 增量时段" in inc_resp.json()["summary"]["content_markdown"]

        # Re-triggering incremental summary with no new turns reuses cached result
        inc_repeat = client.post(f"/api/meetings/{meeting_id}/summarize", json={"incremental": True})
        assert inc_repeat.status_code == 200
        assert inc_repeat.json()["summary"]["content_markdown"] == inc_resp.json()["summary"]["content_markdown"]
        assert inc_repeat.json()["summary"]["turn_count_covered"] == 2

        # Summarize meeting using updated speaker roles
        sum_resp = client.post(f"/api/meetings/{meeting_id}/summarize", json={"incremental": False})
        assert sum_resp.status_code == 200
        assert sum_resp.json()["summary"]["is_incremental"] is False
        assert "张工(后端)" in sum_resp.json()["summary"]["content_markdown"]

        # Verify meeting detail exposes both latest_incremental_summary and latest_final_summary
        detail_with_both = client.get(f"/api/meetings/{meeting_id}").json()
        assert detail_with_both["latest_incremental_summary"] is not None
        assert detail_with_both["latest_incremental_summary"]["is_incremental"] is True
        assert detail_with_both["latest_final_summary"] is not None
        assert detail_with_both["latest_final_summary"]["is_incremental"] is False

        # Verify meetings list includes counts & badges
        list_resp = client.get("/api/meetings?limit=10").json()
        saved_item = next(m for m in list_resp["meetings"] if m["meeting_id"] == meeting_id)
        assert saved_item["turn_count"] == 2
        assert saved_item["has_incremental_summary"] is True
        assert saved_item["has_final_summary"] is True

        # Sectioned streaming summary endpoint + output size / detail config check
        stream_resp = client.post(
            f"/api/meetings/{meeting_id}/summarize/stream",
            json={"incremental": False, "detail_level": "exhaustive"},
        )
        assert stream_resp.status_code == 200
        assert '"event": "section_start"' in stream_resp.text
        assert '"event": "done"' in stream_resp.text

        llm_put = client.put(
            "/api/config/llm",
            json={
                "profile_name": "openai_default",
                "provider": "openai",
                "base_url": "https://api.openai.com/v1",
                "api_key": "",
                "model": "gpt-4o-mini",
                "max_tokens": 8192,
                "summary_detail_level": "exhaustive",
                "set_active": True,
            },
        )
        assert llm_put.status_code == 200
        assert llm_put.json()["summary_detail_level"] == "exhaustive"

        sum_cfg_put = client.put("/api/config/summary", json={"summary_detail_level": "standard"})
        assert sum_cfg_put.status_code == 200
        assert sum_cfg_put.json()["summary_detail_level"] == "standard"

        updated_cfg = client.get("/api/config").json()
        assert updated_cfg["llm"]["summary_detail_level"] == "standard"
        assert updated_cfg["llm"]["profiles"]["openai_default"]["max_tokens"] == 8192
        assert "api_key" not in updated_cfg["llm"]["profiles"]["openai_default"]

        reveal_resp = client.get("/api/config/llm/openai_default/key")
        assert reveal_resp.status_code == 200
        assert reveal_resp.json() == {"profile_name": "openai_default", "api_key": "sk-mock"}
        assert client.get("/api/config/llm/missing_profile/key").status_code == 404

        # Export Markdown check (contains both final and incremental summaries)
        md_resp = client.get(f"/api/meetings/{meeting_id}/export")
        assert md_resp.status_code == 200
        assert "## 完整会议纪要" in md_resp.text
        assert "## 实时增量纪要" in md_resp.text
        assert "张工(后端)" in md_resp.text
        assert "后端接口预计周三联调完成" in md_resp.text

        # Language & speaker mode hot-switch API check
        lang_resp = client.put("/api/config/asr", json={"language": "ja_en"})
        assert lang_resp.status_code == 200
        assert lang_resp.json()["language"] == "ja_en"
        spk_resp = client.put(
            "/api/config/speaker",
            json={
                "local_multi_speaker": False,
                "cluster_match_threshold": 0.70,
                "enable_speaker_split": False,
            },
        )
        assert spk_resp.status_code == 200
        assert spk_resp.json()["local_multi_speaker"] is False
        assert spk_resp.json()["cluster_match_threshold"] == 0.70
        assert spk_resp.json()["enable_speaker_split"] is False

        power_resp = client.put("/api/config/power", json={"cpu_threads": 2})
        assert power_resp.status_code == 200
        assert power_resp.json()["cpu_threads"] == 2

        cfg_resp = client.get("/api/config").json()
        assert cfg_resp["asr"]["language"] == "ja_en"
        assert cfg_resp["asr"]["sherpa_num_threads"] == 2
        assert cfg_resp["speaker"]["sherpa_num_threads"] == 2
        assert cfg_resp["speaker"]["local_multi_speaker"] is False
        assert len(cfg_resp["asr"]["language_presets"]) >= 8

        # Enroll 3s clean voiceprint endpoint test (stubbing hardware mic)
        monkeypatch.setattr(
            "src.api.routes_config.record_default_mic_sample",
            lambda duration_seconds=3.0, target_sample_rate=16000: np.full(
                int(duration_seconds * target_sample_rate), 0.1, dtype=np.float32
            ),
        )
        enroll_resp = client.post(
            "/api/config/voiceprints/enroll",
            json={"display_name": "测试主讲", "role": "架构师", "duration_seconds": 2.0},
        )
        assert enroll_resp.status_code == 200
        assert enroll_resp.json()["voiceprint"]["display_name"] == "测试主讲"

        # Deleting an active live meeting must be rejected with 409
        live_start = client.post("/api/meetings/start", json={"title": "进行中会议"})
        assert live_start.status_code == 200
        live_id = live_start.json()["meeting"]["meeting_id"]
        live_del = client.delete(f"/api/meetings/{live_id}")
        assert live_del.status_code == 409
        client.post("/api/meetings/stop")

        # Rename & delete ended meeting cascades DB + removes export archive files
        rename_ended = client.put(f"/api/meetings/{meeting_id}/title", json={"title": "周会同步-最终定稿"})
        assert rename_ended.status_code == 200
        assert list((tmp_path / "exports").glob(f"*_周会同步-最终定稿_{meeting_id}.md"))

        del_resp = client.delete(f"/api/meetings/{meeting_id}")
        assert del_resp.status_code == 200
        assert del_resp.json()["ok"] is True
        assert del_resp.json()["deleted_archives"] >= 1
        assert client.get(f"/api/meetings/{meeting_id}").status_code == 404
        assert not list((tmp_path / "exports").glob(f"*_{meeting_id}.md"))


def test_pipeline_error_event_published_on_asr_failure(tmp_path: Path) -> None:
    """Verify ASR exceptions inside worker loop publish pipeline.error to WebSocket."""
    class _FailingASREngine:
        def transcribe(self, samples: np.ndarray, sample_rate: int) -> str:
            raise RuntimeError("mock asr failure")

    cfg = AppConfig(
        storage=StorageConfig(
            db_path=str(tmp_path / "err.db"),
            export_dir=str(tmp_path / "exports"),
        ),
        audio=AudioConfig(vad_min_speech_ms=200, vad_silence_ms=200, vad_energy_threshold=0.01),
    )
    fake_audio = _FakeAudioSource()
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=fake_audio,
        asr_engine=_FailingASREngine(),
        embedding_engine=_FakeEmbeddingEngine(),
        llm_provider=_FakeLLMProvider(),
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )
    app = create_app(container=container)

    with TestClient(app) as client:
        with client.websocket_connect("/ws/events") as ws:
            start_resp = client.post("/api/meetings/start", json={"title": "异常测试"})
            assert start_resp.status_code == 200
            meeting_id = start_resp.json()["meeting"]["meeting_id"]
            assert fake_audio.callback is not None

            fake_audio.callback(_voiced_chunk(AudioChannel.LOCAL_MIC, 0.2, 0))
            fake_audio.callback(_voiced_chunk(AudioChannel.LOCAL_MIC, 0.2, 200))
            fake_audio.callback(_silence_chunk(AudioChannel.LOCAL_MIC, 400))

            topics = []
            for _ in range(5):
                msg = ws.receive_json()
                topics.append(msg["topic"])
                if msg["topic"] == "pipeline.error":
                    assert msg["payload"]["meeting_id"] == meeting_id
                    assert "mock asr failure" in msg["payload"]["message"]
                    break
            assert "pipeline.error" in topics
            client.post("/api/meetings/stop")


def test_stale_running_meeting_reconciled_on_startup_and_stop_fallback(tmp_path: Path) -> None:
    """Verify interrupted running meetings auto-finalize on restart and /stop heals orphaned ids."""
    from src.adapters.sqlite_repo import SqliteStorageRepo
    from src.shared.models import MeetingSession, MeetingStatus, TranscriptTurn

    db_path = tmp_path / "stale.db"
    export_dir = tmp_path / "exports"
    seed_repo = SqliteStorageRepo(db_path)
    seed_repo.initialize()
    seed_repo.create_meeting(
        MeetingSession(
            meeting_id="mtg_stale_1",
            title="意外中断的会议",
            status=MeetingStatus.RUNNING,
            started_at="2026-12-07T08:00:00Z",
        )
    )
    seed_repo.save_turn(
        TranscriptTurn(
            turn_id="t_stale_1",
            meeting_id="mtg_stale_1",
            channel=AudioChannel.REMOTE_LOOPBACK,
            speaker_id="rem_1",
            speaker_name="发言人 1",
            speaker_role="",
            text="这是一条中断前保存的发言。",
            start_ms=0,
            end_ms=1000,
        )
    )
    seed_repo.close()

    cfg = AppConfig(
        storage=StorageConfig(db_path=str(db_path), export_dir=str(export_dir)),
    )
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=_FakeAudioSource(),
        asr_engine=_FakeASREngine(),
        embedding_engine=_FakeEmbeddingEngine(),
        llm_provider=_FakeLLMProvider(),
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )
    app = create_app(container=container)

    with TestClient(app) as client:
        lst = client.get("/api/meetings").json()["meetings"]
        stale_row = next(m for m in lst if m["meeting_id"] == "mtg_stale_1")
        assert stale_row["status"] == "ended"
        assert stale_row["is_actually_running"] is False

        detail = client.get("/api/meetings/mtg_stale_1").json()
        assert detail["is_actually_running"] is False
        assert detail["meeting"]["status"] == "ended"
        assert list(export_dir.glob("*_mtg_stale_1.md"))

        # Even if client calls /stop with orphaned meeting_id when pipeline isn't active, it recovers cleanly
        stop_fb = client.post("/api/meetings/stop", json={"meeting_id": "mtg_stale_1", "title": "修复标题"})
        assert stop_fb.status_code == 200
        assert stop_fb.json()["saved"] is True
        assert stop_fb.json()["meeting"]["title"] == "修复标题"


def test_audio_channel_toggles_and_hot_switch(tmp_path: Path) -> None:
    """Verify default-on audio channels, start guard when both off, and live hot-toggling."""

    class _ToggleableAudioSource(_FakeAudioSource):
        def __init__(self) -> None:
            super().__init__()
            self.channel_state: dict[AudioChannel, bool] = {}

        def start(self, on_chunk: Callable[[AudioChunk], None]) -> None:
            super().start(on_chunk)
            self.channel_state = {
                AudioChannel.LOCAL_MIC: True,
                AudioChannel.REMOTE_LOOPBACK: True,
            }

        def set_channel_enabled(self, channel: AudioChannel, enabled: bool) -> dict[str, str]:
            self.channel_state[channel] = enabled
            return {
                ch.value: f"fake-{ch.value}"
                for ch, on in self.channel_state.items()
                if on
            }

    cfg = AppConfig(
        storage=StorageConfig(
            db_path=str(tmp_path / "channels.db"),
            export_dir=str(tmp_path / "exports"),
        ),
        audio=AudioConfig(
            vad_min_speech_ms=200,
            vad_silence_ms=200,
            vad_energy_threshold=0.01,
        ),
        asr=ASRConfig(enable_speech_gate=False),
        speaker=SpeakerConfig(enabled=True, min_embedding_duration_ms=200),
    )
    fake_audio = _ToggleableAudioSource()
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=fake_audio,
        asr_engine=_FakeASREngine(),
        embedding_engine=_FakeEmbeddingEngine(),
        llm_provider=_FakeLLMProvider(),
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )
    app = create_app(container=container)

    with TestClient(app) as client:
        cfg_resp = client.get("/api/config")
        assert cfg_resp.status_code == 200
        assert cfg_resp.json()["audio"] == {"enable_mic": True, "enable_loopback": True}

        # Turning both channels off prevents starting a new meeting
        both_off = client.put("/api/config/audio", json={"enable_mic": False, "enable_loopback": False})
        assert both_off.status_code == 200
        blocked = client.post("/api/meetings/start", json={"title": "应拦截"})
        assert blocked.status_code == 400

        # Re-enable both (default state) and start meeting
        assert client.put("/api/config/audio", json={"enable_mic": True, "enable_loopback": True}).status_code == 200
        start_resp = client.post("/api/meetings/start", json={"title": "双通道开关测试"})
        assert start_resp.status_code == 200
        assert start_resp.json()["audio_channels"] == {"enable_mic": True, "enable_loopback": True}
        meeting_id = start_resp.json()["meeting"]["meeting_id"]

        # Disable local mic while running
        mic_off = client.put("/api/config/audio", json={"enable_mic": False})
        assert mic_off.status_code == 200
        assert mic_off.json()["enable_mic"] is False
        assert mic_off.json()["enable_loopback"] is True
        assert fake_audio.channel_state[AudioChannel.LOCAL_MIC] is False

        assert fake_audio.callback is not None
        # Local mic chunks should be gated out
        fake_audio.callback(_voiced_chunk(AudioChannel.LOCAL_MIC, 0.2, 0))
        fake_audio.callback(_voiced_chunk(AudioChannel.LOCAL_MIC, 0.2, 200))
        fake_audio.callback(_silence_chunk(AudioChannel.LOCAL_MIC, 400))
        # Remote chunks should still be transcribed
        fake_audio.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 0.9, 600))
        fake_audio.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 0.9, 800))
        fake_audio.callback(_silence_chunk(AudioChannel.REMOTE_LOOPBACK, 1000))

        # Re-enable local mic and disable remote loopback while running
        swap = client.put("/api/config/audio", json={"enable_mic": True, "enable_loopback": False})
        assert swap.status_code == 200
        assert fake_audio.channel_state[AudioChannel.LOCAL_MIC] is True
        assert fake_audio.channel_state[AudioChannel.REMOTE_LOOPBACK] is False

        fake_audio.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 0.9, 1200))
        fake_audio.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 0.9, 1400))
        fake_audio.callback(_silence_chunk(AudioChannel.REMOTE_LOOPBACK, 1600))

        fake_audio.callback(_voiced_chunk(AudioChannel.LOCAL_MIC, 0.2, 1800))
        fake_audio.callback(_voiced_chunk(AudioChannel.LOCAL_MIC, 0.2, 2000))
        fake_audio.callback(_silence_chunk(AudioChannel.LOCAL_MIC, 2200))

        stop_resp = client.post("/api/meetings/stop", json={"meeting_id": meeting_id})
        assert stop_resp.status_code == 200
        assert stop_resp.json()["turn_count"] == 2

        turns = client.get(f"/api/meetings/{meeting_id}").json()["turns"]
        assert [t["channel"] for t in turns] == ["remote_loopback", "local_mic"]


def test_merged_summaries_qa_and_voice_question_endpoints(tmp_path: Path) -> None:
    """Verify multi-meeting summary merging, merged Q&A streaming, and live voice Q&A capture."""
    from src.adapters.sqlite_repo import SqliteStorageRepo
    from src.shared.models import MeetingSession, MeetingStatus, MeetingSummary

    class _VoiceAwareFakeLLM(_FakeLLMProvider):
        async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
            assert "轨交2-上午" in user_prompt
            assert "轨交系统-下午" in user_prompt
            yield "两场会议均确认："
            yield "告警凭证按机械类与参数类分别处理。"

    class _VoiceFakeASR(_FakeASREngine):
        def transcribe(self, samples: np.ndarray, sample_rate: int) -> str:
            return "两场会议里告警凭证怎么区分？"

    db_path = tmp_path / "merged_e2e.db"
    seed_repo = SqliteStorageRepo(db_path)
    seed_repo.initialize()
    seed_repo.create_meeting(
        MeetingSession("m_a", "轨交2-上午", MeetingStatus.ENDED, "2026-12-08T09:00:00Z", "2026-12-08T10:00:00Z")
    )
    seed_repo.save_summary(MeetingSummary("m_a", True, "## 增量纪要A\n机械类初稿。", "mock", "openai", 6))
    seed_repo.save_summary(MeetingSummary("m_a", False, "## 完整纪要\n机械类告警需绘制图像。", "mock", "openai", 12))
    seed_repo.create_meeting(
        MeetingSession("m_b", "轨交系统-下午", MeetingStatus.ENDED, "2026-12-08T14:00:00Z", "2026-12-08T15:00:00Z")
    )
    seed_repo.save_summary(MeetingSummary("m_b", True, "## 增量纪要\n参数类告警仅记录一个参数。", "mock", "openai", 18))
    seed_repo.close()

    cfg = AppConfig(
        storage=StorageConfig(db_path=str(db_path), export_dir=str(tmp_path / "exports")),
        audio=AudioConfig(vad_min_speech_ms=200, vad_silence_ms=200, vad_energy_threshold=0.01),
        asr=ASRConfig(enable_speech_gate=False),
        speaker=SpeakerConfig(enabled=False),
    )
    fake_audio = _FakeAudioSource()
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=fake_audio,
        asr_engine=_VoiceFakeASR(),
        llm_provider=_VoiceAwareFakeLLM(),
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )
    app = create_app(container=container)

    with TestClient(app) as client:
        preview = client.post(
            "/api/meetings/merged/preview",
            json={"meeting_ids": ["m_a", "m_b"], "prefer_kind": "auto"},
        )
        assert preview.status_code == 200
        preview_body = preview.json()
        assert len(preview_body["sources"]) == 2
        assert preview_body["sources"][0]["available_kinds"] == ["final", "incremental"]
        assert "机械类告警需绘制图像" in preview_body["merged_markdown"]
        assert "参数类告警仅记录一个参数" in preview_body["merged_markdown"]

        # Verify source_overrides switches dual-summary meeting m_a to incremental
        preview_inc = client.post(
            "/api/meetings/merged/preview",
            json={
                "meeting_ids": ["m_a", "m_b"],
                "prefer_kind": "auto",
                "source_overrides": {"m_a": "incremental"},
            },
        )
        assert preview_inc.status_code == 200
        assert preview_inc.json()["sources"][0]["summary_kind"] == "incremental"
        assert "机械类初稿" in preview_inc.json()["merged_markdown"]

        # Start live meeting so /api/qa/voice/start uses pipeline tap cleanly without hardware devices
        assert client.post("/api/meetings/start", json={"title": "实时连线"}).status_code == 200
        v_start = client.post("/api/qa/voice/start", json={"channel": "remote_loopback"})
        assert v_start.status_code == 200
        assert v_start.json()["mode"] == "pipeline_tap"

        assert fake_audio.callback is not None
        fake_audio.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 0.9, 0))
        fake_audio.callback(_voiced_chunk(AudioChannel.REMOTE_LOOPBACK, 0.9, 200))

        v_stop = client.post("/api/qa/voice/stop")
        assert v_stop.status_code == 200
        recognized_q = v_stop.json()["text"]
        assert recognized_q == "两场会议里告警凭证怎么区分？"

        merged_qa = client.post(
            "/api/meetings/merged/qa/stream",
            json={"meeting_ids": ["m_a", "m_b"], "question": recognized_q},
        )
        assert merged_qa.status_code == 200
        assert "两场会议均确认" in merged_qa.text
        assert "告警凭证按机械类与参数类分别处理" in merged_qa.text

        assert client.post("/api/meetings/stop", json={}).status_code == 200


def test_import_exported_markdown_and_qa(tmp_path: Path) -> None:
    """Verify importing exported Markdown creates a queryable, mergeable, deletable meeting."""
    from src.core.meeting_exporter import build_meeting_markdown
    from src.shared.models import MeetingSession, MeetingStatus, MeetingSummary, TranscriptTurn

    class _ImportQaLLM(_FakeLLMProvider):
        async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
            assert "外部分享会议" in user_prompt or "李四" in user_prompt
            yield "导入会议答复：李四负责接口压测。"

    source_session = MeetingSession(
        meeting_id="mtg_src_99",
        title="外部分享会议",
        status=MeetingStatus.ENDED,
        started_at="2026-12-08T07:00:00+00:00",
        ended_at="2026-12-08T07:30:00+00:00",
    )
    source_turns = [
        TranscriptTurn(
            turn_id="ts_1",
            meeting_id="mtg_src_99",
            channel=AudioChannel.REMOTE_LOOPBACK,
            speaker_id="rem_1",
            speaker_name="李四",
            speaker_role="测试",
            text="我负责周五前完成接口压测。",
            start_ms=5000,
            end_ms=8000,
        )
    ]
    source_summaries = [
        MeetingSummary(
            meeting_id="mtg_src_99",
            is_incremental=False,
            content_markdown="## 1. 结论\n李四负责周五前完成接口压测。",
            model_used="mock",
            provider_used="openai",
            turn_count_covered=1,
        )
    ]
    exported_text = build_meeting_markdown(source_session, source_turns, source_summaries)

    cfg = AppConfig(
        storage=StorageConfig(
            db_path=str(tmp_path / "import_e2e.db"),
            export_dir=str(tmp_path / "exports"),
        )
    )
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=_FakeAudioSource(),
        asr_engine=_FakeASREngine(),
        llm_provider=_ImportQaLLM(),
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )
    app = create_app(container=container)

    with TestClient(app) as client:
        imp_resp = client.post(
            "/api/meetings/import",
            json={"files": [{"filename": "share.md", "content": exported_text}]},
        )
        assert imp_resp.status_code == 200
        imp_body = imp_resp.json()
        assert len(imp_body["imported"]) == 1
        new_id = imp_body["imported"][0]["meeting_id"]
        assert new_id != "mtg_src_99"

        detail = client.get(f"/api/meetings/{new_id}")
        assert detail.status_code == 200
        assert detail.json()["meeting"]["title"] == "外部分享会议"
        assert len(detail.json()["turns"]) == 1

        qa_resp = client.post(
            f"/api/meetings/{new_id}/qa/stream",
            json={"question": "谁负责接口压测？", "source_kind": "turns"},
        )
        assert qa_resp.status_code == 200
        assert "李四负责接口压测" in qa_resp.text

        merged_resp = client.post(
            "/api/meetings/merged/preview",
            json={"meeting_ids": [new_id]},
        )
        assert merged_resp.status_code == 200
        assert "李四负责周五前完成接口压测" in merged_resp.json()["merged_markdown"]

        del_resp = client.delete(f"/api/meetings/{new_id}")
        assert del_resp.status_code == 200
