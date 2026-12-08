"""Unit tests for PCM resampling and dual-channel VAD segmentation."""

from __future__ import annotations

import numpy as np

from src.core.audio_capture import compute_rms, pcm16_to_mono_float32
from src.core.vad_segmenter import DualChannelVadSegmenter
from src.shared.config import AudioConfig
from src.shared.models import AudioChannel, AudioChunk


def _sine_chunk(
    channel: AudioChannel,
    ts_ms: int,
    amplitude: float,
    duration_ms: int = 200,
    sample_rate: int = 16000,
) -> AudioChunk:
    n = int(sample_rate * duration_ms / 1000)
    t = np.linspace(0, duration_ms / 1000.0, n, endpoint=False, dtype=np.float32)
    samples = (amplitude * np.sin(2.0 * np.pi * 440.0 * t)).astype(np.float32)
    return AudioChunk(
        channel=channel,
        samples=samples,
        sample_rate=sample_rate,
        timestamp_ms=ts_ms,
        rms_energy=compute_rms(samples),
    )


def test_resample_and_vad_split() -> None:
    """Verify 48kHz stereo PCM conversion and VAD utterance boundary detection."""
    src_rate = 48000
    n_frames = 4800  # 100ms
    stereo = np.ones((n_frames, 2), dtype=np.int16) * 16384
    mono_16k = pcm16_to_mono_float32(stereo.tobytes(), channels=2, src_sample_rate=src_rate, target_sample_rate=16000)
    assert mono_16k.dtype == np.float32
    assert 1550 <= mono_16k.size <= 1650
    assert 0.45 <= float(np.mean(mono_16k)) <= 0.55

    cfg = AudioConfig(
        vad_min_speech_ms=400,
        vad_silence_ms=400,
        vad_max_speech_ms=5000,
        vad_energy_threshold=0.01,
    )
    vad = DualChannelVadSegmenter(cfg)

    segments = []
    # 600ms speech followed by 400ms silence -> emits 1 segment
    for i in range(3):
        segments.extend(vad.push(_sine_chunk(AudioChannel.REMOTE_LOOPBACK, i * 200, amplitude=0.2)))
    assert segments == []

    for i in range(3, 5):
        segments.extend(vad.push(_sine_chunk(AudioChannel.REMOTE_LOOPBACK, i * 200, amplitude=0.0)))
    assert len(segments) == 1
    assert segments[0].channel == AudioChannel.REMOTE_LOOPBACK
    assert segments[0].duration_ms == 600


def test_echo_suppression_blocks_weak_mic_leak() -> None:
    """Verify weak microphone audio during loud remote playback is suppressed as echo."""
    cfg = AudioConfig(
        vad_min_speech_ms=200,
        vad_silence_ms=200,
        vad_energy_threshold=0.01,
        echo_suppression_ratio=0.4,
    )
    vad = DualChannelVadSegmenter(cfg)

    vad.push(_sine_chunk(AudioChannel.REMOTE_LOOPBACK, 0, amplitude=0.5))
    vad.push(_sine_chunk(AudioChannel.LOCAL_MIC, 100, amplitude=0.05))
    vad.push(_sine_chunk(AudioChannel.LOCAL_MIC, 300, amplitude=0.05))
    flushed = vad.flush_all()

    local_segs = [s for s in flushed if s.channel == AudioChannel.LOCAL_MIC]
    assert local_segs == []


def test_vad_reset_clears_buffered_state() -> None:
    """Verify reset() clears partial speech buffers between meetings."""
    cfg = AudioConfig(vad_min_speech_ms=200, vad_silence_ms=200, vad_energy_threshold=0.01)
    vad = DualChannelVadSegmenter(cfg)
    vad.push(_sine_chunk(AudioChannel.LOCAL_MIC, 0, amplitude=0.2))
    vad.reset()
    assert vad.flush_all() == []


def test_preroll_preserves_soft_onset() -> None:
    """Verify 400ms pre-roll preserves soft speech onset preceding louder syllables."""
    cfg = AudioConfig(vad_min_speech_ms=400, vad_silence_ms=200, vad_energy_threshold=0.003)
    vad = DualChannelVadSegmenter(cfg)

    # Two soft chunks (RMS ~0.0021 < 0.003) followed by two voiced chunks then silence
    vad.push(_sine_chunk(AudioChannel.LOCAL_MIC, 0, amplitude=0.003))
    vad.push(_sine_chunk(AudioChannel.LOCAL_MIC, 200, amplitude=0.003))
    vad.push(_sine_chunk(AudioChannel.LOCAL_MIC, 400, amplitude=0.05))
    vad.push(_sine_chunk(AudioChannel.LOCAL_MIC, 600, amplitude=0.05))
    segs = vad.push(_sine_chunk(AudioChannel.LOCAL_MIC, 800, amplitude=0.0))

    assert len(segs) == 1
    assert segs[0].start_ms == 0
    assert segs[0].samples.size >= 4 * 3200


def test_idle_flush_emits_remote_loopback_when_callbacks_stop() -> None:
    """Verify flush_idle_channels flushes WASAPI loopback utterances when digital silence stops callbacks."""
    cfg = AudioConfig(vad_min_speech_ms=400, vad_silence_ms=450, vad_energy_threshold=0.01)
    vad = DualChannelVadSegmenter(cfg)

    t = 10.0
    assert vad.push(_sine_chunk(AudioChannel.REMOTE_LOOPBACK, 0, amplitude=0.2), now_monotonic=t) == []
    assert vad.push(_sine_chunk(AudioChannel.REMOTE_LOOPBACK, 200, amplitude=0.2), now_monotonic=t + 0.2) == []
    assert vad.push(_sine_chunk(AudioChannel.REMOTE_LOOPBACK, 400, amplitude=0.2), now_monotonic=t + 0.4) == []

    # Before 450ms silence timeout -> not flushed yet
    assert vad.flush_idle_channels(now_monotonic=t + 0.6) == []
    # After 450ms of no callbacks -> flushes cleanly
    flushed = vad.flush_idle_channels(now_monotonic=t + 0.9)
    assert len(flushed) == 1
    assert flushed[0].channel == AudioChannel.REMOTE_LOOPBACK
    assert flushed[0].duration_ms == 600


def test_digital_silence_resample_short_circuit_and_rms() -> None:
    """Verify all-zero PCM skips polyphase resampling while preserving exact 16kHz buffer size."""
    silent_bytes = np.zeros((4800, 2), dtype=np.int16).tobytes()
    out = pcm16_to_mono_float32(silent_bytes, channels=2, src_sample_rate=48000, target_sample_rate=16000)
    assert out.dtype == np.float32
    assert out.size == 1600
    assert compute_rms(out) == 0.0


def test_flush_channel_resets_remote_echo_state() -> None:
    """Verify disabling remote channel flushes its speech and clears echo suppression reference."""
    cfg = AudioConfig(
        vad_min_speech_ms=200,
        vad_silence_ms=200,
        vad_energy_threshold=0.01,
        echo_suppression_ratio=0.8,
    )
    vad = DualChannelVadSegmenter(cfg)

    vad.push(_sine_chunk(AudioChannel.REMOTE_LOOPBACK, 0, amplitude=0.8), now_monotonic=10.0)
    vad.push(_sine_chunk(AudioChannel.REMOTE_LOOPBACK, 200, amplitude=0.8), now_monotonic=10.2)
    flushed = vad.flush_channel(AudioChannel.REMOTE_LOOPBACK)
    assert len(flushed) == 1
    assert flushed[0].channel == AudioChannel.REMOTE_LOOPBACK

    # Immediately after remote is disabled, weak-relative-to-old-remote local speech must not be suppressed.
    vad.push(_sine_chunk(AudioChannel.LOCAL_MIC, 250, amplitude=0.1), now_monotonic=10.25)
    vad.push(_sine_chunk(AudioChannel.LOCAL_MIC, 450, amplitude=0.1), now_monotonic=10.45)
    local_segs = vad.flush_channel(AudioChannel.LOCAL_MIC)
    assert len(local_segs) == 1
    assert local_segs[0].channel == AudioChannel.LOCAL_MIC
