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

from src.core.windows_audio_endpoints import (
    WindowsDefaultEndpoints,
    get_windows_default_endpoints,
    match_wasapi_loopback,
    normalize_device_preference,
    resolve_loopback_targets,
    resolve_mic_target,
)
from src.shared.config import AudioConfig
from src.shared.interfaces import AudioSource
from src.shared.models import AudioChannel, AudioChunk

logger = logging.getLogger(__name__)

DeviceChangeCallback = Callable[[dict[str, str], str], None]
_COMM_HOLD_SECONDS = 1.0
_WATCH_INTERVAL_SECONDS = 2.0
_REBUILD_DEBOUNCE_SECONDS = 1.0
_MAX_RETRY_BACKOFF_SECONDS = 8.0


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
    """Resolve the default output speaker's WASAPI loopback endpoint (exact match first)."""
    default_out_idx = wasapi_info.get("defaultOutputDevice", -1)
    if default_out_idx is None or default_out_idx < 0:
        return None
    default_speakers = pa.get_device_info_by_index(default_out_idx)
    if default_speakers.get("isLoopbackDevice"):
        return default_speakers

    target_name = str(default_speakers.get("name", ""))
    loopbacks = list(pa.get_loopback_device_info_generator())
    return match_wasapi_loopback(loopbacks, target_name)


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


def create_audio_source(
    config: AudioConfig,
    on_devices_changed: Optional[DeviceChangeCallback] = None,
) -> AudioSource:
    """Create the platform-appropriate dual-channel AudioSource implementation."""
    if sys.platform == "darwin":
        from src.core.audio_capture_mac import MacOSDualAudioSource

        return MacOSDualAudioSource(config)
    return WindowsDualAudioSource(config, on_devices_changed=on_devices_changed)


def record_default_mic_sample(
    duration_seconds: float = 3.0,
    target_sample_rate: int = 16000,
    preferred_mic_name: str = "",
) -> np.ndarray:
    """Record a short mono float32 sample from the selected or default microphone."""
    if sys.platform == "darwin":
        from src.core.audio_capture_mac import record_macos_default_mic_sample

        return record_macos_default_mic_sample(
            duration_seconds=duration_seconds,
            target_sample_rate=target_sample_rate,
            preferred_mic_name=preferred_mic_name,
        )
    import pyaudiowpatch as pyaudio

    pa = pyaudio.PyAudio()
    try:
        wasapi = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
        host_idx = wasapi["index"]
        mics = [
            pa.get_device_info_by_index(i)
            for i in range(pa.get_device_count())
            if pa.get_device_info_by_index(i).get("hostApi") == host_idx
            and pa.get_device_info_by_index(i).get("maxInputChannels", 0) > 0
            and not pa.get_device_info_by_index(i).get("isLoopbackDevice", False)
        ]
        fallback_idx = wasapi.get("defaultInputDevice", -1)
        fallback_info = pa.get_device_info_by_index(fallback_idx) if fallback_idx is not None and fallback_idx >= 0 else None
        resolved = resolve_mic_target(mics, get_windows_default_endpoints(), preferred_mic_name, fallback_info)
        if resolved is None:
            raise RuntimeError(
                f"未检测到指定麦克风设备「{preferred_mic_name}」。"
                if normalize_device_preference(preferred_mic_name) not in ("", "auto", "console", "communications")
                else "未检测到默认麦克风设备。"
            )
        _ep_id, info = resolved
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


@dataclass(slots=True)
class _OpenStreamEntry:
    role: str  # "mic" | "console" | "comm" | "manual"
    endpoint_id: str
    device_name: str
    stream: Any


class WindowsDualAudioSource:
    """Captures microphone and WASAPI loopback with dual-role arbitration and hotplug recovery."""

    def __init__(
        self,
        config: AudioConfig,
        on_devices_changed: Optional[DeviceChangeCallback] = None,
        pyaudio_factory: Optional[Callable[[], Any]] = None,
        defaults_provider: Optional[Callable[[], WindowsDefaultEndpoints]] = None,
        watch_interval_sec: float = _WATCH_INTERVAL_SECONDS,
        rebuild_debounce_sec: float = _REBUILD_DEBOUNCE_SECONDS,
    ) -> None:
        self._config = config
        self._on_devices_changed = on_devices_changed
        self._pyaudio_factory = pyaudio_factory
        self._defaults_provider = defaults_provider or get_windows_default_endpoints
        self._watch_interval_sec = max(0.05, float(watch_interval_sec))
        self._rebuild_debounce_sec = max(0.0, float(rebuild_debounce_sec))

        self._pa: Any = None
        self._entries: dict[AudioChannel, list[_OpenStreamEntry]] = {}
        self._on_chunk: Optional[Callable[[AudioChunk], None]] = None
        self._lock = threading.Lock()
        self._arbiter_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._watch_thread: Optional[threading.Thread] = None
        self._running = False
        self._started_monotonic_ms = 0
        self._active_devices: dict[str, str] = {}
        self._last_warning = ""
        self._last_notified_devices: dict[str, str] = {}
        self._last_notified_warning = ""
        self._comm_last_voiced_monotonic = 0.0
        self._dominant_loopback_role = "console"
        self._last_rebuild_monotonic = 0.0
        self._retry_backoff_sec = self._watch_interval_sec
        self._next_missing_retry_monotonic = 0.0

    @property
    def active_devices(self) -> dict[str, str]:
        """Return currently opened device names keyed by channel value."""
        with self._arbiter_lock:
            return dict(self._active_devices)

    @property
    def last_warning(self) -> str:
        """Return the latest non-fatal audio device warning, if any."""
        return self._last_warning

    def set_on_devices_changed(self, callback: Optional[DeviceChangeCallback]) -> None:
        """Register or replace the callback invoked when active devices or warnings change."""
        self._on_devices_changed = callback

    def start(self, on_chunk: Callable[[AudioChunk], None]) -> None:
        """Open WASAPI streams for enabled channels and start the hotplug watchdog thread."""
        with self._lock:
            if self._running:
                return
            self._stop_event.clear()
            self._started_monotonic_ms = int(time.monotonic() * 1000)
            self._on_chunk = on_chunk
            self._running = True
            self._comm_last_voiced_monotonic = 0.0
            self._dominant_loopback_role = "console"
            self._retry_backoff_sec = self._watch_interval_sec
            self._next_missing_retry_monotonic = 0.0
            try:
                devices, warning = self._rebuild_streams_locked("start")
                if not self._entries:
                    raise RuntimeError(warning or "No audio input or loopback stream could be opened.")
                self._last_notified_devices = dict(devices)
                self._last_notified_warning = warning
            except Exception:
                self._teardown_locked()
                raise

            self._watch_thread = threading.Thread(
                target=self._watchdog_loop,
                name="txhy-win-audio-watch",
                daemon=True,
            )
            self._watch_thread.start()

    def set_channel_enabled(self, channel: AudioChannel, enabled: bool) -> dict[str, str]:
        """Dynamically open or close a single channel stream, refreshing PortAudio if missing."""
        notify_payload: Optional[tuple[dict[str, str], str]] = None
        with self._lock:
            if channel == AudioChannel.LOCAL_MIC:
                self._config.enable_mic = enabled
            else:
                self._config.enable_loopback = enabled

            if not self._running or self._on_chunk is None:
                return self.active_devices

            if not enabled:
                self._close_channel_locked(channel)
                warning = self._build_channel_warning_locked()
                self._last_warning = warning
                devices = self.active_devices
                notify_payload = (devices, warning)
            elif self._entries.get(channel):
                return self.active_devices
            else:
                opened = False
                if self._pa is not None:
                    pyaudio_mod = self._import_pyaudio_mod()
                    try:
                        wasapi_info = self._pa.get_host_api_info_by_type(pyaudio_mod.paWASAPI)
                        defaults = self._defaults_provider()
                        opened = self._open_channel_locked(pyaudio_mod, wasapi_info, defaults, channel, self._on_chunk)
                    except Exception:
                        logger.warning("Failed opening %s on existing PyAudio handle; rebuilding", channel.value, exc_info=True)
                        opened = False
                if not opened:
                    # Force full PortAudio re-enumeration so newly connected headsets become visible.
                    devices, warning = self._rebuild_streams_locked("enable_channel_refresh")
                    if not self._entries.get(channel):
                        label = "本地麦克风" if channel == AudioChannel.LOCAL_MIC else "远端扬声器 Loopback"
                        raise RuntimeError(f"未检测到可用{label}设备，无法开启监听。")
                    notify_payload = (devices, warning)
                else:
                    self._refresh_active_devices_locked()
                    warning = self._build_channel_warning_locked()
                    self._last_warning = warning
                    notify_payload = (self.active_devices, warning)

        if notify_payload is not None:
            self._emit_devices_changed(*notify_payload)
        return self.active_devices

    def reload_devices(
        self,
        mic_device_name: Optional[str] = None,
        loopback_device_name: Optional[str] = None,
    ) -> dict[str, str]:
        """Apply updated device preferences immediately via a clean PortAudio rebuild."""
        notify_payload: Optional[tuple[dict[str, str], str]] = None
        with self._lock:
            if mic_device_name is not None:
                self._config.mic_device_name = normalize_device_preference(mic_device_name)
            if loopback_device_name is not None:
                self._config.loopback_device_name = normalize_device_preference(loopback_device_name)
            if not self._running or self._on_chunk is None:
                return self.active_devices
            self._comm_last_voiced_monotonic = 0.0
            self._retry_backoff_sec = self._watch_interval_sec
            self._next_missing_retry_monotonic = 0.0
            devices, warning = self._rebuild_streams_locked("config_change")
            notify_payload = (devices, warning)
        if notify_payload is not None:
            self._emit_devices_changed(*notify_payload)
        return self.active_devices

    def stop(self) -> None:
        """Stop the watchdog thread, close all active streams, and release PyAudio resources."""
        self._stop_event.set()
        watch = self._watch_thread
        if watch is not None and watch is not threading.current_thread():
            watch.join(timeout=3.0)
        with self._lock:
            self._teardown_locked()
            self._watch_thread = None

    def _teardown_locked(self) -> None:
        self._running = False
        self._on_chunk = None
        self._close_all_streams_locked()
        if self._pa is not None:
            try:
                self._pa.terminate()
            except Exception:
                logger.exception("Error terminating PyAudio")
            self._pa = None
        with self._arbiter_lock:
            self._active_devices.clear()
        self._last_warning = ""

    def _import_pyaudio_mod(self) -> Any:
        import pyaudiowpatch as pyaudio

        return pyaudio

    def _create_pa(self, pyaudio_mod: Any) -> Any:
        return self._pyaudio_factory() if self._pyaudio_factory is not None else pyaudio_mod.PyAudio()

    def _close_single_stream(self, stream: Any) -> None:
        try:
            if stream.is_active():
                stream.stop_stream()
            stream.close()
        except Exception:
            logger.exception("Error closing audio stream")

    def _close_channel_locked(self, channel: AudioChannel) -> None:
        for entry in self._entries.pop(channel, []):
            self._close_single_stream(entry.stream)
        self._refresh_active_devices_locked()

    def _close_all_streams_locked(self) -> None:
        for entries in self._entries.values():
            for entry in entries:
                self._close_single_stream(entry.stream)
        self._entries.clear()

    def _rebuild_streams_locked(self, reason: str) -> tuple[dict[str, str], str]:
        pyaudio_mod = self._import_pyaudio_mod()
        self._close_all_streams_locked()
        if self._pa is not None:
            try:
                self._pa.terminate()
            except Exception:
                logger.exception("Error terminating stale PyAudio during %s", reason)
            self._pa = None

        self._pa = self._create_pa(pyaudio_mod)
        self._last_rebuild_monotonic = time.monotonic()
        wasapi_info = self._pa.get_host_api_info_by_type(pyaudio_mod.paWASAPI)
        defaults = self._defaults_provider()
        on_chunk = self._on_chunk

        if on_chunk is not None:
            if self._config.enable_loopback:
                self._open_channel_locked(pyaudio_mod, wasapi_info, defaults, AudioChannel.REMOTE_LOOPBACK, on_chunk)
            if self._config.enable_mic:
                self._open_channel_locked(pyaudio_mod, wasapi_info, defaults, AudioChannel.LOCAL_MIC, on_chunk)

        self._refresh_active_devices_locked()
        warning = self._build_channel_warning_locked()
        self._last_warning = warning
        devices = self.active_devices
        if reason != "start":
            logger.info("Rebuilt Windows audio streams (reason=%s): %s", reason, devices)
        if warning:
            logger.warning("Audio capture warning (reason=%s): %s", reason, warning)
        return devices, warning

    def _build_channel_warning_locked(self) -> str:
        missing: list[str] = []
        if self._config.enable_loopback and not self._entries.get(AudioChannel.REMOTE_LOOPBACK):
            pref = normalize_device_preference(self._config.loopback_device_name)
            missing.append(
                f"未检测到远端扬声器设备「{pref}」"
                if pref not in ("", "auto", "console", "communications")
                else "未检测到可用远端扬声器 Loopback 设备"
            )
        if self._config.enable_mic and not self._entries.get(AudioChannel.LOCAL_MIC):
            pref = normalize_device_preference(self._config.mic_device_name)
            missing.append(
                f"未检测到本地麦克风设备「{pref}」"
                if pref not in ("", "auto", "console", "communications")
                else "未检测到可用本地麦克风设备"
            )
        if not missing:
            return ""
        return "；".join(missing) + "，请检查耳机/音频连接，重连后将自动恢复。"

    def _refresh_active_devices_locked(self) -> None:
        next_map: dict[str, str] = {}
        mic_entries = self._entries.get(AudioChannel.LOCAL_MIC, [])
        if mic_entries:
            next_map[AudioChannel.LOCAL_MIC.value] = mic_entries[0].device_name

        lb_entries = self._entries.get(AudioChannel.REMOTE_LOOPBACK, [])
        if len(lb_entries) == 1:
            next_map[AudioChannel.REMOTE_LOOPBACK.value] = lb_entries[0].device_name
            self._dominant_loopback_role = lb_entries[0].role
        elif len(lb_entries) >= 2:
            active_entry = next(
                (e for e in lb_entries if e.role == self._dominant_loopback_role),
                lb_entries[0],
            )
            standby_entry = next((e for e in lb_entries if e is not active_entry), lb_entries[1])
            next_map[AudioChannel.REMOTE_LOOPBACK.value] = active_entry.device_name
            next_map["remote_loopback_standby"] = standby_entry.device_name
            self._dominant_loopback_role = active_entry.role

        with self._arbiter_lock:
            self._active_devices = next_map

    def _list_pa_wasapi_devices(self, host_idx: int) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        mics: list[dict[str, Any]] = []
        for i in range(self._pa.get_device_count()):
            info = self._pa.get_device_info_by_index(i)
            if info.get("hostApi") != host_idx or info.get("maxInputChannels", 0) <= 0:
                continue
            if not info.get("isLoopbackDevice", False):
                mics.append(info)
        loopbacks = list(self._pa.get_loopback_device_info_generator())
        return mics, loopbacks

    def _open_channel_locked(
        self,
        pyaudio_mod: Any,
        wasapi_info: dict[str, Any],
        defaults: WindowsDefaultEndpoints,
        channel: AudioChannel,
        on_chunk: Callable[[AudioChunk], None],
    ) -> bool:
        host_idx = wasapi_info["index"]
        mics, loopbacks = self._list_pa_wasapi_devices(host_idx)

        if channel == AudioChannel.REMOTE_LOOPBACK:
            fallback_name = ""
            default_out_idx = wasapi_info.get("defaultOutputDevice", -1)
            if default_out_idx is not None and default_out_idx >= 0:
                try:
                    fallback_name = str(self._pa.get_device_info_by_index(default_out_idx).get("name", ""))
                except Exception:
                    fallback_name = ""
            targets = resolve_loopback_targets(
                loopbacks,
                defaults,
                preferred_name=self._config.loopback_device_name,
                fallback_output_name=fallback_name,
            )
            opened_entries: list[_OpenStreamEntry] = []
            for target in targets:
                try:
                    entry = self._open_stream(
                        pyaudio_mod,
                        target.device_info,
                        channel,
                        target.role,
                        target.endpoint_id,
                        on_chunk,
                    )
                    opened_entries.append(entry)
                except Exception:
                    logger.warning(
                        "Failed opening WASAPI loopback (%s): %s",
                        target.role,
                        target.device_info.get("name"),
                        exc_info=True,
                    )
            if opened_entries:
                self._entries[channel] = opened_entries
                return True
            logger.warning("No WASAPI loopback device could be opened; remote audio unavailable.")
            return False

        fallback_mic = None
        mic_idx = wasapi_info.get("defaultInputDevice", -1)
        if mic_idx is not None and mic_idx >= 0:
            try:
                fallback_mic = self._pa.get_device_info_by_index(mic_idx)
            except Exception:
                fallback_mic = None
        resolved_mic = resolve_mic_target(
            mics,
            defaults,
            preferred_name=self._config.mic_device_name,
            fallback_mic_info=fallback_mic,
        )
        if resolved_mic is None:
            logger.warning("No matching WASAPI microphone found; local mic unavailable.")
            return False
        ep_id, mic_dev = resolved_mic
        try:
            entry = self._open_stream(pyaudio_mod, mic_dev, channel, "mic", ep_id, on_chunk)
            self._entries[channel] = [entry]
            return True
        except Exception:
            logger.warning("Failed opening WASAPI microphone: %s", mic_dev.get("name"), exc_info=True)
            return False

    def _should_emit_loopback_chunk(self, role: str, device_name: str, rms: float, now: float) -> bool:
        if role not in ("console", "comm"):
            return True
        with self._arbiter_lock:
            if "remote_loopback_standby" not in self._active_devices:
                return True
            if role == "comm":
                if rms >= self._config.vad_energy_threshold:
                    self._comm_last_voiced_monotonic = now
                if (now - self._comm_last_voiced_monotonic) <= _COMM_HOLD_SECONDS:
                    if self._dominant_loopback_role != "comm":
                        prev = self._active_devices.get(AudioChannel.REMOTE_LOOPBACK.value, "")
                        self._active_devices[AudioChannel.REMOTE_LOOPBACK.value] = device_name
                        if prev and prev != device_name:
                            self._active_devices["remote_loopback_standby"] = prev
                        self._dominant_loopback_role = "comm"
                    return True
                return False

            if (now - self._comm_last_voiced_monotonic) <= _COMM_HOLD_SECONDS:
                return False
            if self._dominant_loopback_role != "console":
                prev = self._active_devices.get(AudioChannel.REMOTE_LOOPBACK.value, "")
                self._active_devices[AudioChannel.REMOTE_LOOPBACK.value] = device_name
                if prev and prev != device_name:
                    self._active_devices["remote_loopback_standby"] = prev
                self._dominant_loopback_role = "console"
            return True

    def _open_stream(
        self,
        pyaudio_mod: Any,
        device_info: dict[str, Any],
        channel: AudioChannel,
        role: str,
        endpoint_id: str,
        on_chunk: Callable[[AudioChunk], None],
    ) -> _OpenStreamEntry:
        src_rate = int(device_info["defaultSampleRate"])
        src_channels = max(1, int(device_info["maxInputChannels"]))
        device_name = str(device_info["name"])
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
                rms = compute_rms(samples)
                now = time.monotonic()
                if channel == AudioChannel.REMOTE_LOOPBACK and not self._should_emit_loopback_chunk(
                    role, device_name, rms, now
                ):
                    return (None, pyaudio_mod.paContinue)
                now_ms = int(now * 1000) - self._started_monotonic_ms
                chunk = AudioChunk(
                    channel=channel,
                    samples=samples,
                    sample_rate=self._config.target_sample_rate,
                    timestamp_ms=max(0, now_ms),
                    rms_energy=rms,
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
        logger.info(
            "Opened %s audio stream (role=%s): %s (%dHz, %dch)",
            channel.value,
            role,
            device_name,
            src_rate,
            src_channels,
        )
        return _OpenStreamEntry(role=role, endpoint_id=endpoint_id, device_name=device_name, stream=stream)

    def _detect_rebuild_reason_locked(self, now: float) -> Optional[str]:
        if not self._running:
            return None
        for channel, entries in self._entries.items():
            for entry in entries:
                try:
                    if not entry.stream.is_active():
                        return f"stream_inactive:{channel.value}"
                except Exception:
                    return f"stream_error:{channel.value}"

        defaults = self._defaults_provider()
        lb_pref = normalize_device_preference(self._config.loopback_device_name)
        mic_pref = normalize_device_preference(self._config.mic_device_name)

        if self._config.enable_loopback and self._entries.get(AudioChannel.REMOTE_LOOPBACK):
            current_lb_ids = {e.endpoint_id for e in self._entries[AudioChannel.REMOTE_LOOPBACK]}
            expected_lb_ids: set[str] = set()
            if lb_pref in ("", "auto"):
                if defaults.console_output:
                    expected_lb_ids.add(defaults.console_output.endpoint_id)
                if defaults.comm_output:
                    expected_lb_ids.add(defaults.comm_output.endpoint_id)
            elif lb_pref == "console" and defaults.console_output:
                expected_lb_ids.add(defaults.console_output.endpoint_id)
            elif lb_pref == "communications" and defaults.comm_output:
                expected_lb_ids.add(defaults.comm_output.endpoint_id)
            if expected_lb_ids and expected_lb_ids != current_lb_ids:
                return "loopback_default_changed"

        if self._config.enable_mic and self._entries.get(AudioChannel.LOCAL_MIC):
            current_mic_id = self._entries[AudioChannel.LOCAL_MIC][0].endpoint_id
            expected_mic_id = ""
            if mic_pref in ("", "auto", "console") and defaults.console_input:
                expected_mic_id = defaults.console_input.endpoint_id
            elif mic_pref == "communications" and defaults.comm_input:
                expected_mic_id = defaults.comm_input.endpoint_id
            if expected_mic_id and expected_mic_id != current_mic_id:
                return "mic_default_changed"

        missing_channel = (
            (self._config.enable_loopback and not self._entries.get(AudioChannel.REMOTE_LOOPBACK))
            or (self._config.enable_mic and not self._entries.get(AudioChannel.LOCAL_MIC))
        )
        if missing_channel and now >= self._next_missing_retry_monotonic:
            return "missing_channel_retry"
        return None

    def _watchdog_loop(self) -> None:
        while not self._stop_event.wait(self._watch_interval_sec):
            notify_payload: Optional[tuple[dict[str, str], str]] = None
            with self._lock:
                if not self._running:
                    break
                now = time.monotonic()
                reason = self._detect_rebuild_reason_locked(now)
                if reason is None:
                    devices = self.active_devices
                    if devices != self._last_notified_devices:
                        notify_payload = (devices, self._last_warning)
                elif (now - self._last_rebuild_monotonic) >= self._rebuild_debounce_sec:
                    try:
                        devices, warning = self._rebuild_streams_locked(reason)
                        if warning:
                            self._retry_backoff_sec = min(_MAX_RETRY_BACKOFF_SECONDS, self._retry_backoff_sec * 2.0)
                            self._next_missing_retry_monotonic = time.monotonic() + self._retry_backoff_sec
                        else:
                            self._retry_backoff_sec = self._watch_interval_sec
                            self._next_missing_retry_monotonic = 0.0
                        notify_payload = (devices, warning)
                    except Exception as exc:
                        self._retry_backoff_sec = min(_MAX_RETRY_BACKOFF_SECONDS, self._retry_backoff_sec * 2.0)
                        self._next_missing_retry_monotonic = time.monotonic() + self._retry_backoff_sec
                        logger.warning("Audio watchdog rebuild failed (reason=%s): %s", reason, exc)
                        notify_payload = (self.active_devices, f"音频设备热重连失败：{exc}")
            if notify_payload is not None:
                self._emit_devices_changed(*notify_payload)

    def _emit_devices_changed(
        self,
        devices: dict[str, str],
        warning: str,
        force: bool = False,
    ) -> None:
        if not force and devices == self._last_notified_devices and warning == self._last_notified_warning:
            return
        self._last_notified_devices = dict(devices)
        self._last_notified_warning = warning
        cb = self._on_devices_changed
        if cb is not None:
            try:
                cb(dict(devices), warning)
            except Exception:
                logger.exception("on_devices_changed callback failed")
