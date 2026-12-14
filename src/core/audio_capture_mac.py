"""macOS dual-channel audio capture (CoreAudio Process Tap / virtual loopback + microphone)."""

from __future__ import annotations

import logging
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import threading
import time
from typing import Any, Callable, Optional

import numpy as np

from src.core.audio_capture import AudioDeviceInfo, compute_rms, pcm16_to_mono_float32
from src.shared.config import AudioConfig
from src.shared.models import AudioChannel, AudioChunk
from src.shared.paths import get_bundle_root, get_source_root

logger = logging.getLogger(__name__)

ENV_MAC_AUDIO_TAP_BIN = "TXHY_MAC_AUDIO_TAP_BIN"
TAP_HELPER_FILENAME = "txhy-audio-tap"
TAP_VIRTUAL_DEVICE_NAME = "系统音频直采 (CoreAudio Process Tap)"
LOOPBACK_DEVICE_KEYWORDS = (
    "blackhole",
    "loopback",
    "soundflower",
    "background music",
    "vb-cable",
    "virtual",
)


def is_virtual_loopback_name(name: str) -> bool:
    """Return True when an input device name matches known macOS virtual loopback drivers."""
    lowered = name.strip().lower()
    return any(kw in lowered for kw in LOOPBACK_DEVICE_KEYWORDS)


def resolve_process_tap_binary() -> Optional[Path]:
    """Locate optional macOS 14.2+ CoreAudio Process Tap helper binary if bundled or configured."""
    override = os.getenv(ENV_MAC_AUDIO_TAP_BIN, "").strip()
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return candidate
        return None

    candidates = [
        get_bundle_root() / TAP_HELPER_FILENAME,
        Path(sys.executable).resolve().parent / TAP_HELPER_FILENAME,
        get_source_root() / "build" / "macos" / TAP_HELPER_FILENAME,
    ]
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK):
            return path
    found = shutil.which(TAP_HELPER_FILENAME)
    return Path(found) if found else None


def is_macos_process_tap_supported() -> bool:
    """Return True when running on macOS 14.2+ and the native Process Tap helper is available."""
    if sys.platform != "darwin":
        return False
    ver_str = platform.mac_ver()[0]
    if ver_str:
        parts = []
        for token in ver_str.split(".")[:2]:
            try:
                parts.append(int(token))
            except ValueError:
                parts.append(0)
        major = parts[0] if len(parts) > 0 else 0
        minor = parts[1] if len(parts) > 1 else 0
        if (major, minor) < (14, 2):
            return False
    return resolve_process_tap_binary() is not None


def _import_sounddevice() -> Any:
    try:
        import sounddevice as sd

        return sd
    except Exception as exc:
        raise RuntimeError(
            "未检测到 macOS 音频采集依赖 sounddevice/PortAudio，请运行 pip install sounddevice。"
        ) from exc


def resolve_macos_mic_device(
    devices: list[dict[str, Any]],
    default_input_idx: int,
    preferred_name: str = "",
) -> Optional[dict[str, Any]]:
    """Select the target macOS microphone device by preferred substring or system default."""
    preferred = preferred_name.strip().lower()
    if preferred:
        for idx, dev in enumerate(devices):
            if int(dev.get("max_input_channels", 0)) <= 0:
                continue
            if preferred in str(dev.get("name", "")).lower():
                return {**dev, "index": idx}

    if 0 <= default_input_idx < len(devices):
        dev = devices[default_input_idx]
        if int(dev.get("max_input_channels", 0)) > 0 and not is_virtual_loopback_name(str(dev.get("name", ""))):
            return {**dev, "index": default_input_idx}

    for idx, dev in enumerate(devices):
        if int(dev.get("max_input_channels", 0)) > 0 and not is_virtual_loopback_name(str(dev.get("name", ""))):
            return {**dev, "index": idx}
    if 0 <= default_input_idx < len(devices) and int(devices[default_input_idx].get("max_input_channels", 0)) > 0:
        return {**devices[default_input_idx], "index": default_input_idx}
    return None


def resolve_macos_loopback_device(
    devices: list[dict[str, Any]],
    preferred_name: str = "",
) -> Optional[dict[str, Any]]:
    """Select a virtual loopback input device (e.g., BlackHole 2ch) for macOS system audio capture."""
    preferred = preferred_name.strip().lower()
    if preferred:
        for idx, dev in enumerate(devices):
            if int(dev.get("max_input_channels", 0)) <= 0:
                continue
            if preferred in str(dev.get("name", "")).lower():
                return {**dev, "index": idx}

    for idx, dev in enumerate(devices):
        if int(dev.get("max_input_channels", 0)) <= 0:
            continue
        if is_virtual_loopback_name(str(dev.get("name", ""))):
            return {**dev, "index": idx}
    return None


def list_macos_devices() -> list[AudioDeviceInfo]:
    """Enumerate available macOS microphones, virtual loopback drivers, and native Process Tap."""
    devices: list[AudioDeviceInfo] = []
    if is_macos_process_tap_supported():
        devices.append(
            AudioDeviceInfo(
                index=-100,
                name=TAP_VIRTUAL_DEVICE_NAME,
                channels=2,
                sample_rate=16000,
                is_loopback=True,
            )
        )

    sd = _import_sounddevice()
    raw_devices = sd.query_devices()
    for idx, info in enumerate(raw_devices):
        in_ch = int(info.get("max_input_channels", 0))
        if in_ch <= 0:
            continue
        name = str(info.get("name", f"Device {idx}"))
        devices.append(
            AudioDeviceInfo(
                index=idx,
                name=name,
                channels=in_ch,
                sample_rate=int(info.get("default_samplerate", 16000)),
                is_loopback=is_virtual_loopback_name(name),
            )
        )
    return devices


def record_macos_default_mic_sample(
    duration_seconds: float = 3.0,
    target_sample_rate: int = 16000,
    preferred_mic_name: str = "",
) -> np.ndarray:
    """Record a short mono float32 sample from the default macOS microphone."""
    sd = _import_sounddevice()
    raw_devices = list(sd.query_devices())
    default_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else -1
    mic_dev = resolve_macos_mic_device(raw_devices, int(default_in or -1), preferred_mic_name)
    if mic_dev is None:
        raise RuntimeError("未检测到可用 macOS 麦克风设备，请在系统设置中检查麦克风权限。")

    src_rate = int(mic_dev.get("default_samplerate", target_sample_rate))
    src_channels = max(1, min(2, int(mic_dev.get("max_input_channels", 1))))
    total_frames = max(256, int(round(src_rate * duration_seconds)))
    frames_per_chunk = max(256, int(src_rate * 0.1))
    raw_parts: list[bytes] = []
    remaining = total_frames

    with sd.RawInputStream(
        samplerate=src_rate,
        blocksize=frames_per_chunk,
        device=int(mic_dev["index"]),
        channels=src_channels,
        dtype="int16",
    ) as stream:
        while remaining > 0:
            read_n = min(frames_per_chunk, remaining)
            data, _overflowed = stream.read(read_n)
            raw_parts.append(bytes(data))
            remaining -= read_n

    return pcm16_to_mono_float32(
        b"".join(raw_parts),
        channels=src_channels,
        src_sample_rate=src_rate,
        target_sample_rate=target_sample_rate,
    )


class MacOSDualAudioSource:
    """Captures macOS microphone and system audio (CoreAudio Process Tap or virtual loopback)."""

    def __init__(self, config: AudioConfig) -> None:
        self._config = config
        self._streams_by_channel: dict[AudioChannel, Any] = {}
        self._tap_proc: Optional[subprocess.Popen[bytes]] = None
        self._tap_thread: Optional[threading.Thread] = None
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
        """Open macOS microphone and/or remote loopback streams."""
        with self._lock:
            if self._running:
                return
            self._started_monotonic_ms = int(time.monotonic() * 1000)
            self._active_devices.clear()
            self._streams_by_channel.clear()
            self._on_chunk = on_chunk
            self._running = True

            try:
                if self._config.enable_loopback:
                    self._open_channel_locked(AudioChannel.REMOTE_LOOPBACK, on_chunk)
                if self._config.enable_mic:
                    self._open_channel_locked(AudioChannel.LOCAL_MIC, on_chunk)
                if not self._active_devices:
                    raise RuntimeError(
                        "未打开任何 macOS 音频通道：请检查系统麦克风权限，或安装 BlackHole 2ch 以捕获远端会议声音。"
                    )
            except Exception:
                self.stop()
                raise

    def set_channel_enabled(self, channel: AudioChannel, enabled: bool) -> dict[str, str]:
        """Dynamically enable or disable microphone / loopback capture while running."""
        with self._lock:
            if not self._running or self._on_chunk is None:
                return dict(self._active_devices)

            if not enabled:
                self._close_channel_locked(channel)
                return dict(self._active_devices)

            if channel.value in self._active_devices:
                return dict(self._active_devices)

            opened = self._open_channel_locked(channel, self._on_chunk)
            if not opened:
                label = (
                    "本地麦克风（请检查 macOS 麦克风权限）"
                    if channel == AudioChannel.LOCAL_MIC
                    else "远端系统音频（请使用 macOS 14.2+ 或配置 BlackHole 2ch 虚拟声卡）"
                )
                raise RuntimeError(f"未检测到可用{label}，无法开启监听。")
            return dict(self._active_devices)

    def stop(self) -> None:
        """Close all macOS audio streams and Process Tap subprocesses."""
        with self._lock:
            self._running = False
            self._on_chunk = None
            for channel in list(self._active_devices.keys()):
                self._close_channel_locked(AudioChannel(channel))
            self._streams_by_channel.clear()
            self._active_devices.clear()

    def _emit_pcm16(
        self,
        raw_bytes: bytes,
        channels: int,
        src_rate: int,
        channel: AudioChannel,
        on_chunk: Callable[[AudioChunk], None],
    ) -> None:
        if not self._running or not raw_bytes:
            return
        samples = pcm16_to_mono_float32(
            raw_bytes,
            channels=channels,
            src_sample_rate=src_rate,
            target_sample_rate=self._config.target_sample_rate,
        )
        if samples.size == 0:
            return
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
            logger.exception("macOS audio chunk consumer failed for channel=%s", channel.value)

    def _open_channel_locked(
        self,
        channel: AudioChannel,
        on_chunk: Callable[[AudioChunk], None],
    ) -> bool:
        if channel == AudioChannel.REMOTE_LOOPBACK:
            if not self._config.loopback_device_name.strip() and self._try_start_process_tap_locked(on_chunk):
                return True
            return self._open_sounddevice_channel_locked(channel, on_chunk)
        return self._open_sounddevice_channel_locked(channel, on_chunk)

    def _try_start_process_tap_locked(self, on_chunk: Callable[[AudioChunk], None]) -> bool:
        if not is_macos_process_tap_supported():
            return False
        helper = resolve_process_tap_binary()
        if helper is None:
            return False

        target_rate = self._config.target_sample_rate
        chunk_bytes = max(512, int(target_rate * self._config.chunk_ms / 1000) * 2)
        try:
            proc = subprocess.Popen(
                [str(helper), "--sample-rate", str(target_rate), "--chunk-ms", str(self._config.chunk_ms)],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                bufsize=chunk_bytes,
            )
        except Exception as exc:
            logger.warning("Failed launching macOS Process Tap helper %s: %s", helper, exc)
            return False

        time.sleep(0.08)
        if proc.poll() is not None:
            err_msg = ""
            if proc.stderr is not None:
                err_msg = proc.stderr.read().decode("utf-8", errors="replace").strip()
            logger.warning("macOS Process Tap helper exited early (%s): %s", proc.returncode, err_msg)
            return False

        def reader_loop() -> None:
            stdout = proc.stdout
            if stdout is None:
                return
            try:
                while self._running and proc.poll() is None:
                    buf = stdout.read(chunk_bytes)
                    if not buf:
                        break
                    self._emit_pcm16(buf, 1, target_rate, AudioChannel.REMOTE_LOOPBACK, on_chunk)
            except Exception:
                logger.exception("Error reading macOS Process Tap stdout stream")

        thread = threading.Thread(target=reader_loop, name="txhy-mac-audio-tap", daemon=True)
        thread.start()
        self._tap_proc = proc
        self._tap_thread = thread
        self._active_devices[AudioChannel.REMOTE_LOOPBACK.value] = TAP_VIRTUAL_DEVICE_NAME
        logger.info("Opened macOS REMOTE_LOOPBACK via CoreAudio Process Tap (%dHz mono)", target_rate)
        return True

    def _open_sounddevice_channel_locked(
        self,
        channel: AudioChannel,
        on_chunk: Callable[[AudioChunk], None],
    ) -> bool:
        sd = _import_sounddevice()
        raw_devices = list(sd.query_devices())
        if channel == AudioChannel.REMOTE_LOOPBACK:
            dev = resolve_macos_loopback_device(raw_devices, self._config.loopback_device_name)
            if dev is None:
                logger.warning("No macOS virtual loopback device (e.g., BlackHole) found; remote audio disabled.")
                return False
        else:
            default_in = sd.default.device[0] if isinstance(sd.default.device, (list, tuple)) else -1
            dev = resolve_macos_mic_device(raw_devices, int(default_in or -1), self._config.mic_device_name)
            if dev is None:
                logger.warning("No macOS microphone input device found; local mic disabled.")
                return False

        src_rate = int(dev.get("default_samplerate", self._config.target_sample_rate))
        src_channels = max(1, min(2, int(dev.get("max_input_channels", 1))))
        frames_per_buffer = max(256, int(src_rate * self._config.chunk_ms / 1000))

        def callback(indata: Any, _frames: int, _time_info: Any, _status: Any) -> None:
            if not self._running:
                return
            self._emit_pcm16(bytes(indata), src_channels, src_rate, channel, on_chunk)

        stream = sd.RawInputStream(
            samplerate=src_rate,
            blocksize=frames_per_buffer,
            device=int(dev["index"]),
            channels=src_channels,
            dtype="int16",
            callback=callback,
        )
        stream.start()
        self._streams_by_channel[channel] = stream
        self._active_devices[channel.value] = str(dev.get("name", f"Device {dev['index']}"))
        logger.info(
            "Opened macOS %s stream: %s (%dHz, %dch)",
            channel.value,
            self._active_devices[channel.value],
            src_rate,
            src_channels,
        )
        return True

    def _close_channel_locked(self, channel: AudioChannel) -> None:
        self._active_devices.pop(channel.value, None)
        if channel == AudioChannel.REMOTE_LOOPBACK and self._tap_proc is not None:
            proc = self._tap_proc
            self._tap_proc = None
            self._tap_thread = None
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            return

        stream = self._streams_by_channel.pop(channel, None)
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                logger.exception("Error closing macOS audio stream for channel=%s", channel.value)
