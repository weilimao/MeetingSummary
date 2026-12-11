"""Unit tests for audio_loader decoding, resampling, and validation."""

from __future__ import annotations

import io
import wave
import numpy as np
import pytest

from src.core.audio_loader import MAX_IMPORT_AUDIO_BYTES, decode_audio_bytes


def _build_wav_bytes(samples: np.ndarray, sample_rate: int = 16000, channels: int = 1) -> bytes:
    pcm = (np.clip(samples, -1.0, 1.0) * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm.tobytes())
    return buf.getvalue()


def test_decode_audio_bytes_stereo_48k_to_mono_16k() -> None:
    """Stereo 48kHz WAV is mixed down to mono and resampled cleanly to 16kHz float32."""
    src_rate = 48000
    duration_sec = 2
    t = np.linspace(0, duration_sec, src_rate * duration_sec, endpoint=False, dtype=np.float32)
    left = 0.4 * np.sin(2 * np.pi * 440 * t)
    right = 0.2 * np.sin(2 * np.pi * 440 * t)
    interleaved = np.column_stack([left, right]).reshape(-1)
    wav_bytes = _build_wav_bytes(interleaved, sample_rate=src_rate, channels=2)

    out = decode_audio_bytes(wav_bytes, "sample.wav", target_sample_rate=16000)
    assert out.dtype == np.float32
    assert out.ndim == 1
    assert abs(out.size - 32000) <= 10
    assert float(np.max(np.abs(out))) <= 1.0
    assert float(np.sqrt(np.mean(out * out))) > 0.1


def test_decode_audio_bytes_caps_duration_and_rejects_invalid_inputs() -> None:
    """Empty, oversized, or corrupted payloads raise clear ValueError messages."""
    with pytest.raises(ValueError, match="为空"):
        decode_audio_bytes(b"", "empty.wav")

    with pytest.raises(ValueError, match="过大"):
        decode_audio_bytes(b"0" * (MAX_IMPORT_AUDIO_BYTES + 1), "huge.wav")

    with pytest.raises(ValueError):
        decode_audio_bytes(b"not-a-valid-audio-stream", "broken.wav")

    # Max seconds cap trims excess duration safely
    long_mono = np.full(16000 * 5, 0.1, dtype=np.float32)
    wav_bytes = _build_wav_bytes(long_mono, sample_rate=16000, channels=1)
    capped = decode_audio_bytes(wav_bytes, "long.wav", target_sample_rate=16000, max_seconds=2)
    assert capped.size == 32000
