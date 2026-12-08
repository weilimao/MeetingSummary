"""Stateful dual-channel Voice Activity Detection (VAD) and utterance segmenter."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import threading
import time
from typing import Optional
import uuid
import numpy as np

from src.shared.config import AudioConfig
from src.shared.models import AudioChannel, AudioChunk, SpeechSegment


@dataclass
class _ChannelBuffer:
    in_speech: bool = False
    start_ms: int = 0
    last_voice_ms: int = 0
    accumulated_ms: int = 0
    silence_ms: int = 0
    last_chunk_monotonic: float = 0.0
    noise_floor: float = 0.002
    chunks: list[np.ndarray] = field(default_factory=list)
    pre_roll: deque[tuple[np.ndarray, int]] = field(default_factory=lambda: deque(maxlen=2))


class DualChannelVadSegmenter:
    """Segments continuous audio chunks into complete utterances per logical channel.

    Uses an adaptive ambient noise floor with a 400ms pre-speech ring buffer so soft
    sentence onsets are preserved, cross-channel echo suppression, and idle-channel
    flushing for Windows WASAPI loopback streams that stop firing during digital silence.
    """

    def __init__(self, config: AudioConfig) -> None:
        self._config = config
        self._lock = threading.Lock()
        self._buffers: dict[AudioChannel, _ChannelBuffer] = {
            AudioChannel.LOCAL_MIC: _ChannelBuffer(noise_floor=config.vad_energy_threshold),
            AudioChannel.REMOTE_LOOPBACK: _ChannelBuffer(noise_floor=config.vad_energy_threshold),
        }
        self._last_remote_energy: float = 0.0
        self._last_remote_ts_ms: int = -10_000
        self._last_remote_monotonic: float = 0.0

    def reset(self) -> None:
        """Clear buffered speech and echo state before starting a new meeting."""
        with self._lock:
            for buf in self._buffers.values():
                buf.in_speech = False
                buf.start_ms = 0
                buf.last_voice_ms = 0
                buf.accumulated_ms = 0
                buf.silence_ms = 0
                buf.last_chunk_monotonic = 0.0
                buf.noise_floor = self._config.vad_energy_threshold
                buf.chunks.clear()
                buf.pre_roll.clear()
            self._last_remote_energy = 0.0
            self._last_remote_ts_ms = -10_000
            self._last_remote_monotonic = 0.0

    def _effective_threshold(self, buf: _ChannelBuffer) -> float:
        base = self._config.vad_energy_threshold
        ceiling = max(base, 0.012)
        return min(max(base, buf.noise_floor * 2.5), ceiling)

    def push(self, chunk: AudioChunk, now_monotonic: Optional[float] = None) -> list[SpeechSegment]:
        """Consume an AudioChunk and return zero or more completed SpeechSegments."""
        now = time.monotonic() if now_monotonic is None else now_monotonic
        with self._lock:
            if chunk.channel == AudioChannel.REMOTE_LOOPBACK:
                self._last_remote_energy = chunk.rms_energy
                self._last_remote_ts_ms = chunk.timestamp_ms
                self._last_remote_monotonic = now

            buf = self._buffers[chunk.channel]
            buf.last_chunk_monotonic = now
            threshold = self._effective_threshold(buf)
            is_voiced = chunk.rms_energy >= threshold
            if (
                chunk.channel == AudioChannel.LOCAL_MIC
                and is_voiced
                and (
                    (chunk.timestamp_ms - self._last_remote_ts_ms) <= 400
                    or (self._last_remote_monotonic > 0 and (now - self._last_remote_monotonic) <= 0.45)
                )
                and self._last_remote_energy > self._config.vad_energy_threshold
                and chunk.rms_energy < self._last_remote_energy * self._config.echo_suppression_ratio
            ):
                is_voiced = False

            chunk_dur_ms = max(1, int(round(len(chunk.samples) * 1000 / chunk.sample_rate)))
            emitted: list[SpeechSegment] = []

            if is_voiced:
                if not buf.in_speech:
                    buf.in_speech = True
                    buf.silence_ms = 0
                    buf.chunks.clear()
                    pre_ms = sum(dur for _, dur in buf.pre_roll)
                    buf.start_ms = max(0, chunk.timestamp_ms - pre_ms)
                    buf.accumulated_ms = pre_ms
                    for pre_samples, _ in buf.pre_roll:
                        buf.chunks.append(pre_samples)
                    buf.pre_roll.clear()
                buf.chunks.append(chunk.samples)
                buf.accumulated_ms += chunk_dur_ms
                buf.last_voice_ms = chunk.timestamp_ms + chunk_dur_ms
                buf.silence_ms = 0

                if buf.accumulated_ms >= self._config.vad_max_speech_ms:
                    seg = self._flush_buffer(chunk.channel, buf, force_end_ms=buf.last_voice_ms)
                    if seg is not None:
                        emitted.append(seg)
            elif buf.in_speech:
                buf.chunks.append(chunk.samples)
                buf.accumulated_ms += chunk_dur_ms
                buf.silence_ms += chunk_dur_ms
                if buf.silence_ms >= self._config.vad_silence_ms:
                    seg = self._flush_buffer(chunk.channel, buf, force_end_ms=buf.last_voice_ms)
                    if seg is not None:
                        emitted.append(seg)
            else:
                buf.noise_floor = 0.9 * buf.noise_floor + 0.1 * chunk.rms_energy
                buf.pre_roll.append((chunk.samples, chunk_dur_ms))

            return emitted

    def flush_idle_channels(self, now_monotonic: Optional[float] = None) -> list[SpeechSegment]:
        """Flush channels whose stream stopped firing chunks for longer than vad_silence_ms."""
        now = time.monotonic() if now_monotonic is None else now_monotonic
        silence_sec = self._config.vad_silence_ms / 1000.0
        emitted: list[SpeechSegment] = []
        with self._lock:
            if self._last_remote_monotonic > 0 and (now - self._last_remote_monotonic) > 0.45:
                self._last_remote_energy = 0.0
            for channel, buf in self._buffers.items():
                if (
                    buf.in_speech
                    and buf.chunks
                    and buf.last_chunk_monotonic > 0
                    and (now - buf.last_chunk_monotonic) >= silence_sec
                ):
                    seg = self._flush_buffer(channel, buf, force_end_ms=buf.last_voice_ms)
                    if seg is not None:
                        emitted.append(seg)
        return emitted

    def flush_channel(self, channel: AudioChannel) -> list[SpeechSegment]:
        """Flush buffered speech for a disabled channel and clear transient echo/pre-roll state."""
        emitted: list[SpeechSegment] = []
        with self._lock:
            buf = self._buffers[channel]
            if buf.in_speech and buf.chunks:
                seg = self._flush_buffer(channel, buf, force_end_ms=buf.last_voice_ms)
                if seg is not None:
                    emitted.append(seg)
            buf.in_speech = False
            buf.start_ms = 0
            buf.last_voice_ms = 0
            buf.accumulated_ms = 0
            buf.silence_ms = 0
            buf.last_chunk_monotonic = 0.0
            buf.noise_floor = self._config.vad_energy_threshold
            buf.chunks.clear()
            buf.pre_roll.clear()
            if channel == AudioChannel.REMOTE_LOOPBACK:
                self._last_remote_energy = 0.0
                self._last_remote_ts_ms = -10_000
                self._last_remote_monotonic = 0.0
        return emitted

    def flush_all(self) -> list[SpeechSegment]:
        """Flush any buffered active speech across all channels when meeting stops."""
        emitted: list[SpeechSegment] = []
        with self._lock:
            for channel, buf in self._buffers.items():
                if buf.in_speech and buf.chunks:
                    seg = self._flush_buffer(channel, buf, force_end_ms=buf.last_voice_ms)
                    if seg is not None:
                        emitted.append(seg)
        return emitted

    def _flush_buffer(
        self,
        channel: AudioChannel,
        buf: _ChannelBuffer,
        force_end_ms: int,
    ) -> SpeechSegment | None:
        audio = np.concatenate(buf.chunks) if buf.chunks else np.empty(0, dtype=np.float32)
        start_ms = buf.start_ms
        end_ms = max(start_ms, force_end_ms)
        voiced_ms = end_ms - start_ms

        buf.in_speech = False
        buf.chunks.clear()
        buf.accumulated_ms = 0
        buf.silence_ms = 0

        if voiced_ms < self._config.vad_min_speech_ms or audio.size == 0:
            return None

        return SpeechSegment(
            segment_id=f"seg_{uuid.uuid4().hex[:12]}",
            channel=channel,
            samples=audio,
            sample_rate=self._config.target_sample_rate,
            start_ms=start_ms,
            end_ms=end_ms,
        )
