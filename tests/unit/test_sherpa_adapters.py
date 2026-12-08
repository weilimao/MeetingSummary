"""Unit tests for GPU-free sherpa-onnx adapters, model inspection, and runtime-mode switching."""

from __future__ import annotations

from pathlib import Path
import wave
from fastapi.testclient import TestClient
import numpy as np
import pytest

from src.adapters.asr_sherpa import SherpaOnnxASREngine
from src.adapters.speaker_sherpa import SherpaOnnxEmbeddingEngine
from src.api.container import AppContainer
from src.api.server import create_app
from src.shared.config import ASRConfig, AppConfig, SpeakerConfig, StorageConfig
from src.shared.model_manager import inspect_local_models


def test_sherpa_missing_models_behavior(tmp_path: Path) -> None:
    """Verify clear error on missing ASR model and graceful None fallback on missing speaker model."""
    asr_dir = tmp_path / "models" / "sensevoice"
    spk_file = tmp_path / "models" / "campplus.onnx"

    status = inspect_local_models(asr_dir, spk_file)
    assert status.asr_ready is False
    assert status.speaker_ready is False

    asr = SherpaOnnxASREngine(ASRConfig(provider="sherpa_onnx", sherpa_model_dir=str(asr_dir)))
    with pytest.raises(FileNotFoundError, match="未找到本地离线 ASR 模型文件"):
        asr.transcribe(np.ones(1600, dtype=np.float32), 16000)

    spk = SherpaOnnxEmbeddingEngine(
        SpeakerConfig(backend="sherpa_onnx", sherpa_speaker_model=str(spk_file))
    )
    assert spk.extract_embedding(np.ones(1600, dtype=np.float32), 16000) is None


def test_runtime_mode_api_switch_and_guard(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify switching between light_cpu and gpu_large via API with capability guarding."""
    cfg = AppConfig(
        storage=StorageConfig(db_path=str(tmp_path / "mode_test.db")),
    )
    container = AppContainer.create(config=cfg, config_path=tmp_path / "config.yaml")
    app = create_app(container=container)

    with TestClient(app) as client:
        # 1. Default mode is light_cpu
        resp = client.get("/api/config/runtime-mode")
        assert resp.status_code == 200
        assert resp.json()["runtime_mode"] == "light_cpu"

        # 2. Simulate missing GPU dependencies -> gpu_large rejected cleanly with 400
        monkeypatch.setattr(
            "src.api.routes_config._probe_capabilities",
            lambda: {
                "sherpa_onnx_installed": True,
                "funasr_installed": False,
                "torch_installed": False,
                "cuda_available": False,
                "gpu_name": None,
                "gpu_large_ready": False,
            },
        )
        fail_resp = client.put("/api/config/runtime-mode", json={"mode": "gpu_large"})
        assert fail_resp.status_code == 400

        # 3. Simulate GPU dependencies present -> switches cleanly to gpu_large and back
        monkeypatch.setattr(
            "src.api.routes_config._probe_capabilities",
            lambda: {
                "sherpa_onnx_installed": True,
                "funasr_installed": True,
                "torch_installed": True,
                "cuda_available": True,
                "gpu_name": "NVIDIA GeForce RTX 5070 Laptop GPU",
                "gpu_large_ready": True,
            },
        )
        ok_gpu = client.put("/api/config/runtime-mode", json={"mode": "gpu_large"})
        assert ok_gpu.status_code == 200
        assert ok_gpu.json()["runtime_mode"] == "gpu_large"
        assert ok_gpu.json()["asr_provider"] == "funasr"

        ok_cpu = client.put("/api/config/runtime-mode", json={"mode": "light_cpu"})
        assert ok_cpu.status_code == 200
        assert ok_cpu.json()["runtime_mode"] == "light_cpu"
        assert ok_cpu.json()["asr_provider"] == "sherpa_onnx"


def test_sherpa_transcribe_uses_decode_stream_and_real_models() -> None:
    """Verify decode_stream, noise/event filtering, mixed-language guard, and real models."""
    class _FakeResult:
        def __init__(self, text: str, lang: str = "<|zh|>", event: str = "<|Speech|>") -> None:
            self.text = text
            self.lang = lang
            self.event = event

    class _FakeStream:
        def __init__(self, result: _FakeResult) -> None:
            self.result = result

        def accept_waveform(self, sr: int, audio: np.ndarray) -> None:
            pass

    class _FakeRecognizer:
        def __init__(self, text: str, lang: str = "<|zh|>", event: str = "<|Speech|>") -> None:
            self._result = _FakeResult(text=text, lang=lang, event=event)
            self.decoded = False

        def create_stream(self) -> _FakeStream:
            return _FakeStream(self._result)

        def decode_stream(self, stream: _FakeStream) -> None:
            self.decoded = True

    engine = SherpaOnnxASREngine(ASRConfig(provider="sherpa_onnx", sherpa_language="zh_en"))
    # 1. Valid Chinese speech passes
    rec_ok = _FakeRecognizer("测试识别文本", lang="<|zh|>")
    engine._recognizers["auto"] = rec_ok
    assert engine.transcribe(np.ones(1600, dtype=np.float32), 16000) == "测试识别文本"
    assert rec_ok.decoded is True

    # 2. Punctuation-only noise and BGM events are dropped
    engine._recognizers["auto"] = _FakeRecognizer(".", lang="<|en|>")
    assert engine.transcribe(np.ones(1600, dtype=np.float32), 16000) == ""

    engine._recognizers["auto"] = _FakeRecognizer("yeah", lang="<|en|>", event="<|BGM|>")
    assert engine.transcribe(np.ones(1600, dtype=np.float32), 16000) == ""

    # Full sentence with light BGM must NOT be dropped
    engine._recognizers["auto"] = _FakeRecognizer("今天开会讨论接口方案。", lang="<|zh|>", event="<|BGM|>")
    assert engine.transcribe(np.ones(1600, dtype=np.float32), 16000) == "今天开会讨论接口方案。"

    # 3. Korean hallucination in zh_en triggers primary zh fallback and drops if still Korean
    engine._recognizers["auto"] = _FakeRecognizer("비아찬수.", lang="<|ko|>")
    engine._recognizers["zh"] = _FakeRecognizer("回退中文。", lang="<|zh|>")
    assert engine.transcribe(np.ones(1600, dtype=np.float32), 16000) == "回退中文。"

    zh_wav = Path("models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/test_wavs/zh.wav")
    ja_wav = Path("models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/test_wavs/ja.wav")
    spk_model = Path("models/3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx")
    if zh_wav.is_file() and spk_model.is_file():
        with wave.open(str(zh_wav), "rb") as wf:
            sr = wf.getframerate()
            pcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        real_asr = SherpaOnnxASREngine(ASRConfig(provider="sherpa_onnx", sherpa_language="zh_en"))
        text = real_asr.transcribe(pcm, sr)
        assert "早上" in text or "9点" in text

        if ja_wav.is_file():
            with wave.open(str(ja_wav), "rb") as wf:
                jsr = wf.getframerate()
                jpcm = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
            ja_asr = SherpaOnnxASREngine(ASRConfig(provider="sherpa_onnx", sherpa_language="ja_en"))
            assert len(ja_asr.transcribe(jpcm, jsr)) > 4

        real_spk = SherpaOnnxEmbeddingEngine(SpeakerConfig(backend="sherpa_onnx"))
        emb = real_spk.extract_embedding(pcm, sr)
        assert emb is not None
        assert emb.ndim == 1 and emb.size > 0
        assert np.isclose(np.linalg.norm(emb), 1.0, atol=1e-4)

        # Quiet speech + DC offset must yield virtually identical voiceprint after normalization
        emb_quiet = real_spk.extract_embedding((pcm * 0.15 + 0.02).astype(np.float32), sr)
        assert emb_quiet is not None
        assert float(np.dot(emb, emb_quiet)) > 0.96
