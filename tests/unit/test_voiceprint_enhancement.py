"""Unit tests for voiceprint threshold alignment, voiced_samples extraction, and long-audio blending."""

from __future__ import annotations

from pathlib import Path
import numpy as np

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.core.speaker_manager import SpeakerManager
from src.core.speaker_splitter import SpeakerChangeSplitter
from src.shared.config import SpeakerConfig
from src.shared.models import AudioChannel, SpeechSegment


class _MeanSignEmbedder:
    """Maps voiced content (> 0.05) vs silence-diluted content cleanly."""

    def __init__(self) -> None:
        self.calls: list[int] = []

    def extract_embedding(self, samples: np.ndarray, sample_rate: int):
        self.calls.append(int(samples.size))
        mean_val = float(np.mean(samples))
        if mean_val >= 0.35:
            return np.array([1.0, 0.0, 0.0, 0.0], dtype=np.float32)
        return np.array([0.0, 1.0, 0.0, 0.0], dtype=np.float32)


def test_default_registry_threshold_and_voiced_samples_bypass_padding(tmp_path: Path) -> None:
    """Verify default registry threshold is 0.55 and voiced_samples skips edge silence padding."""
    assert SpeakerConfig().registry_match_threshold == 0.55

    repo = SqliteStorageRepo(tmp_path / "voiced_slice.db")
    repo.initialize()
    try:
        embedder = _MeanSignEmbedder()
        mgr = SpeakerManager(SpeakerConfig(enabled=True, local_multi_speaker=True), embedder, repo)
        mgr.enroll_voiceprint(
            "大哥",
            "研发人员",
            samples=np.full(16000 * 2, 0.45, dtype=np.float32),
            sample_rate=16000,
        )

        # Simulate SpeakerChangeSplitter output: padded samples (mean diluted < 0.35) + pure voiced_samples
        class _BoundsGate:
            def split_speech_regions_with_bounds(self, samples: np.ndarray, sample_rate: int):
                return [((0, int(samples.size)), (8000, 24000))]

        padded = np.concatenate(
            [
                np.zeros(8000, dtype=np.float32),
                np.full(16000, 0.45, dtype=np.float32),
                np.zeros(8000, dtype=np.float32),
            ]
        )
        raw_seg = SpeechSegment(
            segment_id="seg_pad",
            channel=AudioChannel.LOCAL_MIC,
            samples=padded,
            sample_rate=16000,
            start_ms=0,
            end_ms=2000,
        )
        splitter = SpeakerChangeSplitter(
            embedding_engine=None,
            speech_gate=_BoundsGate(),  # type: ignore[arg-type]
            enabled=True,
        )
        pieces = splitter.split(raw_seg)
        assert len(pieces) == 1
        assert pieces[0].speech_gated is True
        assert pieces[0].voiced_samples is not None
        assert pieces[0].voiced_samples.size == 16000

        identified = mgr.identify(pieces[0])
        assert identified.display_name == "大哥"
        assert identified.role == "研发人员"
    finally:
        repo.close()


def test_long_audio_enrollment_blends_multiple_core_windows(tmp_path: Path) -> None:
    """Long (>5s) imported solo audio extracts up to 3 core windows instead of one giant buffer."""
    repo = SqliteStorageRepo(tmp_path / "long_enroll.db")
    repo.initialize()
    try:
        embedder = _MeanSignEmbedder()
        mgr = SpeakerManager(SpeakerConfig(enabled=True), embedder, repo)

        long_speech = np.full(16000 * 12, 0.45, dtype=np.float32)
        profile = mgr.enroll_voiceprint("长音频测试", "嘉宾", samples=long_speech, sample_rate=16000)
        assert profile.is_registered is True
        assert profile.anchor_duration_ms == 12000
        assert len(embedder.calls) == 3
        assert all(sz == int(3.5 * 16000) for sz in embedder.calls)
    finally:
        repo.close()
