"""Unit tests for TurnAudioStore encoding, atomic writes, path safety, and cleanup."""

from __future__ import annotations

import os
from pathlib import Path
import time
import numpy as np
import pytest
import soundfile as sf

from src.core.turn_audio_store import TurnAudioStore
from src.shared.config import StorageConfig


def _make_speech_wave(duration_s: float = 2.0, sample_rate: int = 16000) -> np.ndarray:
    t = np.arange(int(duration_s * sample_rate), dtype=np.float32) / sample_rate
    env = 0.5 + 0.5 * np.sin(2 * np.pi * 3.0 * t)
    return (env * 0.25 * np.sin(2 * np.pi * 220.0 * t)).astype(np.float32)


def test_default_storage_config_disables_turn_audio() -> None:
    cfg = StorageConfig()
    assert cfg.enable_turn_audio is False
    assert cfg.audio_dir == "data/audio"
    assert cfg.audio_bitrate_preset == "standard_32k"
    assert cfg.audio_retention_days == 0


def test_disabled_store_writes_nothing(tmp_path: Path) -> None:
    cfg = StorageConfig(audio_dir=str(tmp_path / "audio"), enable_turn_audio=False)
    store = TurnAudioStore(cfg)
    rel = store.save_turn_audio("mtg_01", "turn_01", _make_speech_wave(), 16000)
    assert rel == ""
    assert not (tmp_path / "audio").exists()


@pytest.mark.parametrize(
    ("preset", "min_bytes", "max_bytes"),
    [
        ("standard_32k", 6000, 12000),
        ("compact_24k", 4500, 9500),
    ],
)
def test_save_and_resolve_mp3_presets(
    tmp_path: Path,
    preset: str,
    min_bytes: int,
    max_bytes: int,
) -> None:
    audio_dir = tmp_path / "audio"
    cfg = StorageConfig(
        audio_dir=str(audio_dir),
        enable_turn_audio=True,
        audio_bitrate_preset=preset,  # type: ignore[arg-type]
    )
    store = TurnAudioStore(cfg)
    samples = _make_speech_wave(duration_s=2.0, sample_rate=16000)

    rel = store.save_turn_audio("mtg_abc", "turn_001", samples, 16000)
    assert rel == "mtg_abc/turn_001.mp3"

    resolved = store.resolve_audio_file(rel)
    assert resolved is not None and resolved.is_file()
    size = resolved.stat().st_size
    assert min_bytes <= size <= max_bytes

    # Ensure atomic replace left no leftover temp files.
    leftovers = list((audio_dir / "mtg_abc").glob(".*tmp*"))
    assert leftovers == []

    decoded, sr = sf.read(str(resolved))
    assert sr == 16000
    assert decoded.size >= 30000


def test_path_traversal_and_unsafe_ids_rejected(tmp_path: Path) -> None:
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    outside = tmp_path / "secret.mp3"
    outside.write_bytes(b"secret")

    store = TurnAudioStore(StorageConfig(audio_dir=str(audio_dir), enable_turn_audio=True))
    assert store.save_turn_audio("../escape", "turn_1", _make_speech_wave(), 16000) == ""
    assert store.save_turn_audio("mtg_1", "a/b", _make_speech_wave(), 16000) == ""
    assert store.resolve_audio_file("../secret.mp3") is None
    assert store.resolve_audio_file(str(outside)) is None
    assert store.delete_meeting_audio("../") == 0
    assert outside.exists()


def test_delete_meeting_audio_and_cleanup_retention(tmp_path: Path) -> None:
    audio_dir = tmp_path / "audio"
    cfg = StorageConfig(audio_dir=str(audio_dir), enable_turn_audio=True)
    store = TurnAudioStore(cfg)
    wave = _make_speech_wave(duration_s=1.0)

    rel_old = store.save_turn_audio("mtg_old", "turn_1", wave, 16000)
    rel_new = store.save_turn_audio("mtg_new", "turn_2", wave, 16000)
    rel_active = store.save_turn_audio("mtg_live", "turn_3", wave, 16000)

    old_file = store.resolve_audio_file(rel_old)
    assert old_file is not None
    old_mtime = time.time() - 40 * 86400
    os.utime(old_file, (old_mtime, old_mtime))

    stats = store.get_stats()
    assert stats["file_count"] == 3
    assert stats["meeting_count"] == 3
    assert int(stats["total_bytes"]) > 0

    cleaned = store.cleanup(older_than_days=30, exclude_meeting_id="mtg_live")
    assert cleaned["deleted_files"] == 1
    assert cleaned["cleared_rel_paths"] == [rel_old]
    assert not old_file.exists()
    assert not (audio_dir / "mtg_old").exists()
    assert store.resolve_audio_file(rel_new) is not None
    assert store.resolve_audio_file(rel_active) is not None

    deleted_all = store.cleanup(delete_all=True, exclude_meeting_id="mtg_live")
    assert deleted_all["deleted_files"] == 1
    assert deleted_all["skipped_active_meeting"] is True
    assert deleted_all["cleared_rel_paths"] == [rel_new]
    assert store.resolve_audio_file(rel_active) is not None

    assert store.delete_meeting_audio("mtg_live") == 1
    assert store.get_stats()["file_count"] == 0
