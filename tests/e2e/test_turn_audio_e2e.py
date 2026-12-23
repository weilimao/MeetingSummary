"""End-to-end tests for per-turn audio persistence, REST playback, cascade delete, and cleanup."""

from __future__ import annotations

from pathlib import Path
import sqlite3
from unittest.mock import patch
from fastapi.testclient import TestClient
import numpy as np

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.api.container import AppContainer
from src.api.server import create_app
from src.shared.config import AppConfig, StorageConfig
from src.shared.models import AudioChannel, MeetingSession, MeetingStatus, SpeechSegment


class _FakeAudioSource:
    active_devices = {"local_mic": "mock", "remote_loopback": "mock"}

    def start(self, on_chunk) -> None:
        return None

    def stop(self) -> None:
        return None


class _FakeASR:
    def transcribe(self, samples: np.ndarray, sample_rate: int) -> str:
        return "这是一条测试发言"


class _FakeEmbedding:
    def extract_embedding(self, samples: np.ndarray, sample_rate: int):
        return None


class _FakeLLM:
    provider_name = "mock"
    model_name = "mock"

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        return "ok"

    async def stream_complete(self, system_prompt: str, user_prompt: str):
        yield "ok"


def _build_test_client(tmp_path: Path, enable_turn_audio: bool = False):
    cfg = AppConfig(
        storage=StorageConfig(
            db_path=str(tmp_path / "data" / "meetings.db"),
            export_dir=str(tmp_path / "data" / "exports"),
            audio_dir=str(tmp_path / "data" / "audio"),
            enable_turn_audio=enable_turn_audio,
        )
    )
    cfg.asr.enable_speech_gate = False
    cfg.speaker.enabled = False
    cfg.speaker.enable_speaker_split = False
    cfg_path = tmp_path / "config.yaml"
    container = AppContainer.create(
        config=cfg,
        config_path=cfg_path,
        audio_source=_FakeAudioSource(),
        asr_engine=_FakeASR(),
        embedding_engine=_FakeEmbedding(),
        llm_provider=_FakeLLM(),
    )
    app = create_app(container=container, web_dir=tmp_path / "empty_web")
    return TestClient(app), container, cfg_path


def test_legacy_sqlite_schema_migration_adds_audio_column(tmp_path: Path) -> None:
    db_path = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(
        """
        CREATE TABLE meetings (
            meeting_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            ended_at TEXT,
            external_meeting_code TEXT
        );
        CREATE TABLE transcript_turns (
            turn_id TEXT PRIMARY KEY,
            meeting_id TEXT NOT NULL,
            channel TEXT NOT NULL,
            speaker_id TEXT NOT NULL,
            speaker_name TEXT NOT NULL,
            speaker_role TEXT NOT NULL DEFAULT '',
            text TEXT NOT NULL,
            start_ms INTEGER NOT NULL,
            end_ms INTEGER NOT NULL,
            confidence REAL NOT NULL DEFAULT 1.0,
            created_at TEXT NOT NULL
        );
        INSERT INTO meetings VALUES ('mtg_old', '历史会议', 'ended', '2026-12-01T00:00:00Z', '2026-12-01T00:10:00Z', NULL);
        INSERT INTO transcript_turns VALUES ('turn_old', 'mtg_old', 'remote_loopback', 'spk_1', '发言人 1', '', '老数据文本', 0, 2000, 1.0, '2026-12-01T00:00:00Z');
        """
    )
    conn.commit()
    conn.close()

    repo = SqliteStorageRepo(db_path)
    repo.initialize()
    try:
        turns = repo.list_turns("mtg_old")
        assert len(turns) == 1
        assert turns[0].text == "老数据文本"
        assert turns[0].audio_rel_path == ""
        assert repo.get_turn_audio_path("mtg_old", "turn_old") == ""
        assert repo.get_turn_audio_path("mtg_old", "missing") is None
    finally:
        repo.close()


def test_turn_audio_default_off_toggle_playback_cascade_delete_and_cleanup(tmp_path: Path) -> None:
    client, container, cfg_path = _build_test_client(tmp_path, enable_turn_audio=False)
    with client:
        # 1. Verify default OFF via storage endpoint.
        st = client.get("/api/storage/audio")
        assert st.status_code == 200
        assert st.json()["enable_turn_audio"] is False
        assert st.json()["stats"]["file_count"] == 0

        # Create ended meeting with default OFF -> no audio persisted.
        m1 = MeetingSession(
            meeting_id="mtg_off",
            title="默认关闭测试",
            status=MeetingStatus.ENDED,
            started_at="2026-12-23T01:00:00Z",
        )
        container.repo.create_meeting(m1)
        t_arr = np.arange(16000, dtype=np.float32) / 16000.0
        wave = (0.25 * np.sin(2 * np.pi * 240.0 * t_arr)).astype(np.float32)
        seg = SpeechSegment(
            segment_id="seg_1",
            channel=AudioChannel.REMOTE_LOOPBACK,
            samples=wave,
            sample_rate=16000,
            start_ms=0,
            end_ms=1000,
        )
        turn_off = container.pipeline.process_segment_sync("mtg_off", seg)
        assert turn_off is not None
        assert turn_off.audio_rel_path == ""
        assert client.get(f"/api/meetings/mtg_off/turns/{turn_off.turn_id}/audio").status_code == 404
        detail_off = client.get("/api/meetings/mtg_off").json()
        assert detail_off["turns"][0]["has_audio"] is False

        # 2. Toggle ON and persist to config.yaml.
        upd = client.put(
            "/api/storage/audio",
            json={"enable_turn_audio": True, "audio_bitrate_preset": "compact_24k"},
        )
        assert upd.status_code == 200
        assert upd.json()["enable_turn_audio"] is True
        assert upd.json()["audio_bitrate_preset"] == "compact_24k"
        assert "enable_turn_audio: true" in cfg_path.read_text(encoding="utf-8")

        # 3. Record new turn -> MP3 persisted, playable with Range support.
        m2 = MeetingSession(
            meeting_id="mtg_on",
            title="开启录音测试",
            status=MeetingStatus.ENDED,
            started_at="2026-12-23T02:00:00Z",
        )
        container.repo.create_meeting(m2)
        turn_on = container.pipeline.process_segment_sync("mtg_on", seg)
        assert turn_on is not None
        assert turn_on.audio_rel_path == f"mtg_on/{turn_on.turn_id}.mp3"

        detail_on = client.get("/api/meetings/mtg_on").json()
        assert detail_on["turns"][0]["has_audio"] is True

        audio_resp = client.get(f"/api/meetings/mtg_on/turns/{turn_on.turn_id}/audio")
        assert audio_resp.status_code == 200
        assert audio_resp.headers["content-type"].startswith("audio/mpeg")
        assert len(audio_resp.content) > 1000

        range_resp = client.get(
            f"/api/meetings/mtg_on/turns/{turn_on.turn_id}/audio",
            headers={"Range": "bytes=0-127"},
        )
        assert range_resp.status_code == 206
        assert len(range_resp.content) == 128

        # 4. Audio encode failure degrades gracefully without dropping transcript text.
        assert container.turn_audio_store is not None
        with patch.object(container.turn_audio_store, "save_turn_audio", side_effect=OSError("disk full")):
            turn_fallback = container.pipeline.process_segment_sync("mtg_on", seg)
        assert turn_fallback is not None
        assert turn_fallback.text == "这是一条测试发言"
        assert turn_fallback.audio_rel_path == ""

        # 5. Manual cleanup removes audio while keeping transcript text intact.
        m3 = MeetingSession(
            meeting_id="mtg_clean",
            title="清理测试",
            status=MeetingStatus.ENDED,
            started_at="2026-12-23T03:00:00Z",
        )
        container.repo.create_meeting(m3)
        turn_clean = container.pipeline.process_segment_sync("mtg_clean", seg)
        assert turn_clean is not None and turn_clean.audio_rel_path != ""

        # Cascade delete removes mtg_on audio folder immediately.
        del_resp = client.delete("/api/meetings/mtg_on")
        assert del_resp.status_code == 200
        assert del_resp.json()["deleted_audio_files"] == 1
        assert not (tmp_path / "data" / "audio" / "mtg_on").exists()

        # Cleanup all clears mtg_clean audio while preserving text row.
        clean_resp = client.post("/api/storage/audio/cleanup", json={"delete_all": True})
        assert clean_resp.status_code == 200
        assert clean_resp.json()["deleted_files"] == 1
        assert clean_resp.json()["stats"]["file_count"] == 0
        detail_clean = client.get("/api/meetings/mtg_clean").json()
        assert len(detail_clean["turns"]) == 1
        assert detail_clean["turns"][0]["text"] == "这是一条测试发言"
        assert detail_clean["turns"][0]["has_audio"] is False
