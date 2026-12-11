"""End-to-end integration tests for voiceprint audio import and threshold updates."""

from __future__ import annotations

import base64
import io
from pathlib import Path
import wave
from fastapi.testclient import TestClient
import numpy as np
import pytest

from src.api.container import AppContainer
from src.api.server import create_app
from src.core.speech_gate import SileroSpeechGate
from src.shared.config import ASRConfig, AppConfig, AudioConfig, SpeakerConfig, StorageConfig
from src.shared.models import AudioChannel, AudioChunk


class _FakeAudioSource:
    def __init__(self) -> None:
        self.callback = None

    def start(self, on_chunk) -> None:
        self.callback = on_chunk

    def stop(self) -> None:
        return None


class _FakeASREngine:
    def transcribe(self, samples: np.ndarray, sample_rate: int) -> str:
        return "今天星期几"


class _TagEmbeddingEngine:
    def extract_embedding(self, samples: np.ndarray, sample_rate: int):
        mean_val = float(np.mean(samples))
        if mean_val > 0.25:
            return np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
        return np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)


def _wav_base64(amplitude: float, duration_sec: float = 2.5, sample_rate: int = 16000) -> str:
    samples = np.full(int(sample_rate * duration_sec), amplitude, dtype=np.float32)
    pcm = (samples * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_voiceprint_import_and_registry_threshold_e2e(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Import WAV voiceprint, tune registry_match_threshold, and verify live local mic matches name."""
    tag_embedder = _TagEmbeddingEngine()
    disabled_gate = SileroSpeechGate("unused.onnx", enabled=False)
    monkeypatch.setattr("src.api.container.build_embedding_engine", lambda _cfg: tag_embedder)
    monkeypatch.setattr("src.api.container.build_speech_gate", lambda _cfg: disabled_gate)

    cfg = AppConfig(
        storage=StorageConfig(
            db_path=str(tmp_path / "vp_e2e.db"),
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
            registry_match_threshold=0.72,
            min_embedding_duration_ms=200,
            local_multi_speaker=True,
        ),
    )
    fake_audio = _FakeAudioSource()
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=fake_audio,
        asr_engine=_FakeASREngine(),
        embedding_engine=tag_embedder,
        speech_gate=disabled_gate,
    )
    app = create_app(container=container)

    with TestClient(app) as client:
        # 1. Lower legacy 0.72 registry threshold via API and verify persistence
        upd = client.put(
            "/api/config/speaker",
            json={"registry_match_threshold": 0.55, "local_multi_speaker": True},
        )
        assert upd.status_code == 200
        assert upd.json()["registry_match_threshold"] == 0.55

        cfg_resp = client.get("/api/config")
        assert cfg_resp.status_code == 200
        assert cfg_resp.json()["speaker"]["registry_match_threshold"] == 0.55

        # 2. Import WAV audio file to enroll voiceprint
        imp = client.post(
            "/api/config/voiceprints/import",
            json={
                "display_name": "大哥",
                "role": "研发人员",
                "filename": "boss.wav",
                "audio_base64": _wav_base64(0.40, duration_sec=2.5),
            },
        )
        assert imp.status_code == 200
        imp_data = imp.json()
        assert imp_data["ok"] is True
        assert imp_data["voiceprint"]["display_name"] == "大哥"
        assert imp_data["voiceprint"]["role"] == "研发人员"
        assert imp_data["voiced_ms"] >= 2000

        # 3. Start meeting and send matching local mic speech -> resolves to 大哥 instead of 本地发言人 1
        start_resp = client.post("/api/meetings/start", json={"title": "声纹回归验证"})
        assert start_resp.status_code == 200
        meeting_id = start_resp.json()["meeting"]["meeting_id"]

        assert fake_audio.callback is not None
        for ts in (0, 200, 400, 600):
            fake_audio.callback(
                AudioChunk(
                    channel=AudioChannel.LOCAL_MIC,
                    samples=np.full(3200, 0.40, dtype=np.float32),
                    sample_rate=16000,
                    timestamp_ms=ts,
                    rms_energy=0.40,
                )
            )
        fake_audio.callback(
            AudioChunk(
                channel=AudioChannel.LOCAL_MIC,
                samples=np.zeros(3200, dtype=np.float32),
                sample_rate=16000,
                timestamp_ms=800,
                rms_energy=0.0,
            )
        )

        stop_resp = client.post("/api/meetings/stop", json={})
        assert stop_resp.status_code == 200

        detail = client.get(f"/api/meetings/{meeting_id}")
        assert detail.status_code == 200
        turns = detail.json()["turns"]
        assert len(turns) == 1
        assert turns[0]["speaker_name"] == "大哥"
        assert turns[0]["speaker_role"] == "研发人员"
