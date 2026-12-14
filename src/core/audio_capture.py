"""Cross-platform dual-channel audio capture factory and Windows WASAPI implementation."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from math import gcd
import sys
import threading
import time
from typing import Any, Callable, Optional
import numpy as np
from scipy.signal import resample_poly

from src.shared.config import AudioConfig
from src.shared.interfaces import AudioSource
from src.shared.models import AudioChannel, AudioChunk

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class AudioDeviceInfo:
    """Descriptor for an available capture or loopback endpoint."""

    index: int
    name: str
    channels: int
    sample_rate: int
    is_loopback: bool


def pcm16_to_mono_float32(
    raw_bytes: bytes,
    channels: int,
    src_sample_rate: int,
    target_sample_rate: int,
) -> np.ndarray:
    """Convert interleaved int16 PCM bytes to 16kHz mono float32 in [-1.0, 1.0]."""
    pcm = np.frombuffer(raw_bytes, dtype=np.int16)
    if pcm.size == 0:
        return np.empty(0, dtype=np.float32)

    usable = (pcm.size // max(1, channels)) * max(1, channels)
    frame_count = usable // max(1, channels)
    if frame_count == 0:
        return np.empty(0, dtype=np.float32)

    # Short-circuit digital silence (e.g., idle WASAPI loopback/muted mic) to avoid FIR resampling.
    if not np.any(pcm[:usable]):
        out_len = (
            frame_count
            if src_sample_rate == target_sample_rate
            else max(1, int(np.ceil(frame_count * target_sample_rate / src_sample_rate)))
        )
        return np.zeros(out_len, dtype=np.float32)

    if channels > 1:
        pcm = pcm[:usable].reshape(-1, channels).mean(axis=1)

    mono = pcm.astype(np.float32) / 32768.0
    if src_sample_rate != target_sample_rate and mono.size > 0:
        divisor = gcd(src_sample_rate, target_sample_rate)
        up = target_sample_rate // divisor
        down = src_sample_rate // divisor
        mono = resample_poly(mono, up, down).astype(np.float32)
    return mono


def compute_rms(samples: np.ndarray) -> float:
    """Compute root-mean-square energy of a float32 audio buffer."""
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(float(np.dot(samples, samples)) / samples.size))


def resolve_default_wasapi_loopback(pa: Any, wasapi_info: dict[str, Any]) -> Optional[dict[str, Any]]:
    """Resolve the default output speaker's WASAPI loopback endpoint."""
    default_out_idx = wasapi_info.get("defaultOutputDevice", -1)
    if default_out_idx is None or default_out_idx < 0:
        return None
    default_speakers = pa.get_device_info_by_index(default_out_idx)
    if default_speakers.get("isLoopbackDevice"):
        return default_speakers

    target_name = str(default_speakers.get("name", ""))
    for loopback in pa.get_loopback_device_info_generator():
        if target_name in str(loopback.get("name", "")):
            return loopback
    return None


def list_wasapi_devices() -> list[AudioDeviceInfo]:
    """Enumerate available microphone and WASAPI loopback endpoints on Windows."""
    import pyaudiowpatch as pyaudio

    devices: list[AudioDeviceInfo] = []
    pa = pyaudio.PyAudio()
    try:
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        host_idx = wasapi["index"]
        for i in range(pa.get_device_count()):
            info = pa.get_device_info_by_index(i)
            if info.get("hostApi") != host_idx or info.get("maxInputChannels", 0) <= 0:
                continue
            devices.append(
                AudioDeviceInfo(
                    index=int(info["index"]),
                    name=str(info["name"]),
                    channels=int(info["maxInputChannels"]),
                    sample_rate=int(info["defaultSampleRate"]),
                    is_loopback=bool(info.get("isLoopbackDevice", False)),
                )
            )
    finally:
        pa.terminate()
    return devices


def list_audio_devices() -> list[AudioDeviceInfo]:
    """Enumerate available input and loopback endpoints for the current operating system."""
    if sys.platform == "darwin":
        from src.core.audio_capture_mac import list_macos_devices

        return list_macos_devices()
    return list_wasapi_devices()


def create_audio_source(config: AudioConfig) -> AudioSource:
    """Create the platform-appropriate dual-channel AudioSource implementation."""
    if sys.platform == "darwin":
        from src.core.audio_capture_mac import MacOSDualAudioSource

        return MacOSDualAudioSource(config)
    return WindowsDualAudioSource(config)


def record_default_mic_sample(
    duration_seconds: float = 3.0,
    target_sample_rate: int = 16000,
) -> np.ndarray:
    """Record a short mono float32 sample from the default microphone."""
    if sys.platform == "darwin":
        from src.core.audio_capture_mac import record_macos_default_mic_sample

        return record_macos_default_mic_sample(
            duration_seconds=duration_seconds,
            target_sample_rate=target_sample_rate,
        )
    import pyaudiowpatch as pyaudio

    pa = pyaudio.PyAudio()
    try:
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        mic_idx = wasapi.get("defaultInputDevice", -1)
        if mic_idx is None or mic_idx < 0:
            raise RuntimeError("未检测到默认麦克风设备。")
        info = pa.get_device_info_by_index(mic_idx)
        src_rate = int(info["defaultSampleRate"])
        src_channels = max(1, int(info["maxInputChannels"]))
        frames_per_chunk = max(256, int(src_rate * 0.1))
        total_chunks = max(1, int(round(duration_seconds / 0.1)))
        raw_parts: list[bytes] = []

        stream = pa.open(
            format=pyaudio.paInt16,
            channels=src_channels,
            rate=src_rate,
            input=True,
            input_device_index=int(info["index"]),
            frames_per_buffer=frames_per_chunk,
        )
        try:
            for _ in range(total_chunks):
                raw_parts.append(stream.read(frames_per_chunk, exception_on_overflow=False))
        finally:
            if stream.is_active():
                stream.stop_stream()
            stream.close()

        return pcm16_to_mono_float32(
            b"".join(raw_parts),
            channels=src_channels,
            src_sample_rate=src_rate,
            target_sample_rate=target_sample_rate,
        )
    finally:
        pa.terminate()


class WindowsDualAudioSource:
    """Captures both default microphone and default speaker WASAPI loopback concurrently."""

    def __init__(self, config: AudioConfig) -> None:
        self._config = config
        self._pa: Any = None
        self._streams_by_channel: dict[AudioChannel, Any] = {}
        self._on_chunk: Optional[Callable[[AudioChunk], None]] = None
        self._lock = threading.Lock()
        self._running = False
        self._started_monotonic_ms = 0
        self._active_devices: dict[str, str] = {}

    @property
    def active_devices(self) -> dict[str, str]:
        """Return currently opened device names keyed by channel value."""
        return dict(self._active_devices)

    def start(self, on_chunk: Callable[[AudioChunk], None]) -> None:
        """Open WASAPI streams for microphone and system loopback."""
        import pyaudiowpatch as pyaudio

        with self._lock:
            if self._running:
                return

            self._pa = pyaudio.PyAudio()
            self._started_monotonic_ms = int(time.monotonic() * 1000)
            self._active_devices.clear()
            self._streams_by_channel.clear()
            self._on_chunk = on_chunk
            self._running = True

            try:
                wasapi_info = self._pa.get_host_api_info_by_type(pyaudio.paWASAPI)

                if self._config.enable_loopback:
                    self._open_channel_stream(pyaudio, wasapi_info, AudioChannel.REMOTE_LOOPBACK, on_chunk)

                if self._config.enable_mic:
                    self._open_channel_stream(pyaudio, wasapi_info, AudioChannel.LOCAL_MIC, on_chunk)

                if not self._streams_by_channel:
                    raise RuntimeError("No audio input or loopback stream could be opened.")
            except Exception:
                self.stop()
                raise

    def set_channel_enabled(self, channel: AudioChannel, enabled: bool) -> dict[str, str]:
        """Dynamically open or close a single channel stream while capture is running."""
        with self._lock:
            if not self._running or self._pa is None or self._on_chunk is None:
                return dict(self._active_devices)

            if not enabled:
                stream = self._streams_by_channel.pop(channel, None)
                if stream is not None:
                    self._close_single_stream(stream)
                self._active_devices.pop(channel.value, None)
                logger.info("Disabled live audio stream for channel=%s", channel.value)
                return dict(self._active_devices)

            if channel in self._streams_by_channel:
                return dict(self._active_devices)

            import pyaudiowpatch as pyaudio

            wasapi_info = self._pa.get_host_api_info_by_type(pyaudio.paWASAPI)
            opened = self._open_channel_stream(pyaudio, wasapi_info, channel, self._on_chunk)
            if not opened:
                label = "本地麦克风" if channel == AudioChannel.LOCAL_MIC else "远端扬声器 Loopback"
                raise RuntimeError(f"未检测到可用{label}设备，无法开启监听。")
            return dict(self._active_devices)

    def stop(self) -> None:
        """Close all active streams and release PyAudio resources."""
        with self._lock:
            self._running = False
            self._on_chunk = None
            for stream in self._streams_by_channel.values():
                self._close_single_stream(stream)
            self._streams_by_channel.clear()
            self._active_devices.clear()
            if self._pa is not None:
                try:
                    self._pa.terminate()
                except Exception:
                    logger.exception("Error terminating PyAudio")
                self._pa = None

    def _close_single_stream(self, stream: Any) -> None:
        try:
            if stream.is_active():
                stream.stop_stream()
            stream.close()
        except Exception:
            logger.exception("Error closing audio stream")

    def _open_channel_stream(
        self,
        pyaudio_mod: Any,
        wasapi_info: dict[str, Any],
        channel: AudioChannel,
        on_chunk: Callable[[AudioChunk], None],
    ) -> bool:
        if channel == AudioChannel.REMOTE_LOOPBACK:
            loopback_dev = self._resolve_default_loopback(pyaudio_mod, wasapi_info)
            if loopback_dev is None:
                logger.warning("Default WASAPI loopback device not found; remote audio disabled.")
                return False
            self._open_stream(pyaudio_mod, loopback_dev, channel, on_chunk)
            return True

        mic_idx = wasapi_info.get("defaultInputDevice", -1)
        if mic_idx is None or mic_idx < 0:
            logger.warning("Default WASAPI microphone not found; local mic disabled.")
            return False
        mic_dev = self._pa.get_device_info_by_index(mic_idx)
        self._open_stream(pyaudio_mod, mic_dev, channel, on_chunk)
        return True

    def _resolve_default_loopback(self, pyaudio_mod: Any, wasapi_info: dict[str, Any]) -> Optional[dict[str, Any]]:
        return resolve_default_wasapi_loopback(self._pa, wasapi_info)

    def _open_stream(
        self,
        pyaudio_mod: Any,
        device_info: dict[str, Any],
        channel: AudioChannel,
        on_chunk: Callable[[AudioChunk], None],
    ) -> None:
        src_rate = int(device_info["defaultSampleRate"])
        src_channels = max(1, int(device_info["maxInputChannels"]))
        frames_per_buffer = max(256, int(src_rate * self._config.chunk_ms / 1000))

        def callback(in_data: bytes, _frame_count: int, _time_info: dict, _status: int) -> tuple[None, int]:
            if not self._running:
                return (None, pyaudio_mod.paComplete)
            samples = pcm16_to_mono_float32(
                in_data,
                channels=src_channels,
                src_sample_rate=src_rate,
                target_sample_rate=self._config.target_sample_rate,
            )
            if samples.size > 0:
                now_ms = int(time.monotonic() * 1000) - self._started_monotonic_ms
                chunk = AudioChunk(
                    channel=channel,
                    samples=samples,
                    sample_rate=self._config.target_sample_rate,
                    timestamp_ms=max(0, now_ms),
                    rms_energy=compute_rms(samples),
                )
                try:
                    on_chunk(chunk)
                except Exception:
                    logger.exception("Audio chunk consumer failed for channel=%s", channel.value)
            return (None, pyaudio_mod.paContinue)

        stream = self._pa.open(
            format=pyaudio_mod.paInt16,
            channels=src_channels,
            rate=src_rate,
            input=True,
            input_device_index=int(device_info["index"]),
            frames_per_buffer=frames_per_buffer,
            stream_callback=callback,
        )
        stream.start_stream()
        self._streams_by_channel[channel] = stream
        self._active_devices[channel.value] = str(device_info["name"])
        logger.info(
            "Opened %s audio stream: %s (%dHz, %dch)",
            channel.value,
            device_info["name"],
            src_rate,
            src_channels,
        )
