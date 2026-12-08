"""Unit tests for sub-segment speaker-change splitting on rapid turn transitions."""

from __future__ import annotations

from pathlib import Path
import wave
import numpy as np

from src.adapters.speaker_sherpa import SherpaOnnxEmbeddingEngine
from src.core.speaker_splitter import SpeakerChangeSplitter
from src.core.speech_gate import SileroSpeechGate
from src.shared.config import SpeakerConfig
from src.shared.models import AudioChannel, SpeechSegment


class _SegmentRegionStubEmbedder:
    """Returns vector A for samples < 0.0 and vector B for samples >= 0.0."""

    def extract_embedding(self, samples: np.ndarray, sample_rate: int) -> np.ndarray:
        mean_val = float(np.mean(samples))
        if mean_val < 0.0:
            return np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
        return np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)


def test_splitter_separates_zero_gap_and_keeps_single_speaker() -> None:
    """Verify 0ms-gap speaker transition is split near low-energy point while single speaker stays whole."""
    sr = 16000
    part_a = np.full(int(2.4 * sr), -0.2, dtype=np.float32)
    dip = np.zeros(int(0.06 * sr), dtype=np.float32)
    part_b = np.full(int(2.4 * sr), 0.2, dtype=np.float32)
    combined = np.concatenate([part_a, dip, part_b])

    seg_multi = SpeechSegment(
        segment_id="seg_multi",
        channel=AudioChannel.LOCAL_MIC,
        samples=combined,
        sample_rate=sr,
        start_ms=1000,
        end_ms=1000 + int(combined.size * 1000 / sr),
    )

    splitter = SpeakerChangeSplitter(
        embedding_engine=_SegmentRegionStubEmbedder(),
        speech_gate=None,
        change_threshold=0.45,
        enabled=True,
    )
    pieces = splitter.split(seg_multi)
    assert len(pieces) == 2
    assert 2000 <= pieces[0].duration_ms <= 2800
    assert 2000 <= pieces[1].duration_ms <= 2800
    assert pieces[1].start_ms >= pieces[0].end_ms - 5

    # Single-speaker 4.8s segment must remain 1 piece
    single = SpeechSegment(
        segment_id="seg_single",
        channel=AudioChannel.LOCAL_MIC,
        samples=np.full(int(4.8 * sr), -0.2, dtype=np.float32),
        sample_rate=sr,
        start_ms=0,
        end_ms=4800,
    )
    assert len(splitter.split(single)) == 1


def test_splitter_real_campp_and_silero_zero_gap() -> None:
    """Verify real Silero + CAM++ detects rapid 0ms-gap speaker switch across two wavs."""
    vad_path = Path("models/silero_vad.onnx")
    spk_path = Path("models/3dspeaker_speech_campplus_sv_zh_en_16k-common_advanced.onnx")
    zh_wav = Path("models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/test_wavs/zh.wav")
    en_wav = Path("models/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17/test_wavs/en.wav")
    if not (vad_path.is_file() and spk_path.is_file() and zh_wav.is_file() and en_wav.is_file()):
        return

    def _read(p: Path) -> np.ndarray:
        with wave.open(str(p), "rb") as wf:
            return np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0

    mixed = np.concatenate([_read(zh_wav)[:48000], _read(en_wav)[:48000]])
    seg = SpeechSegment(
        segment_id="seg_real_mix",
        channel=AudioChannel.LOCAL_MIC,
        samples=mixed,
        sample_rate=16000,
        start_ms=0,
        end_ms=6000,
    )
    gate = SileroSpeechGate(vad_path, threshold=0.35, enabled=True)
    emb = SherpaOnnxEmbeddingEngine(SpeakerConfig(backend="sherpa_onnx"))
    splitter = SpeakerChangeSplitter(emb, speech_gate=gate, change_threshold=0.45, enabled=True)

    pieces = splitter.split(seg)
    assert len(pieces) >= 2
