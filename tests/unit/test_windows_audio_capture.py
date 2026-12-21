"""Targeted unit & API tests for Windows CoreAudio endpoint matching, dual-role loopback, and hotplug recovery."""

from __future__ import annotations

from pathlib import Path
import sys
import threading
import time
import types

from fastapi.testclient import TestClient
import numpy as np
import pytest

from src.api.container import AppContainer
from src.api.server import create_app
from src.core import audio_capture
from src.core.qa_voice_recorder import QaVoiceRecorder
from src.core.windows_audio_endpoints import (
    AudioEndpointRef,
    WindowsDefaultEndpoints,
    match_wasapi_loopback,
    resolve_loopback_targets,
    resolve_mic_target,
)
from src.shared.config import AppConfig, AudioConfig, StorageConfig
from src.shared.models import AudioChannel, AudioChunk


class _FakeStream:
    def __init__(self, device_idx: int, callback, active: bool = True) -> None:
        self.device_idx = device_idx
        self.callback = callback
        self._active = active
        self.stopped = False
        self.closed = False

    def start_stream(self) -> None:
        pass

    def is_active(self) -> bool:
        return self._active

    def set_active(self, value: bool) -> None:
        self._active = value

    def stop_stream(self) -> None:
        self.stopped = True

    def close(self) -> None:
        self.closed = True


class _FakePyAudio:
    def __init__(self, devices: list[dict], default_out: int = 0, default_in: int = 10) -> None:
        self._devices = devices
        self._default_out = default_out
        self._default_in = default_in
        self.terminated = False
        self.opened_streams: list[_FakeStream] = []

    def get_host_api_info_by_type(self, _api_type: int) -> dict:
        return {"index": 2, "defaultOutputDevice": self._default_out, "defaultInputDevice": self._default_in}

    def get_device_count(self) -> int:
        return len(self._devices)

    def get_device_info_by_index(self, index: int) -> dict:
        return self._devices[index]

    def get_loopback_device_info_generator(self):
        return (d for d in self._devices if d.get("isLoopbackDevice"))

    def open(self, input_device_index: int, stream_callback=None, **_kwargs) -> _FakeStream:
        st = _FakeStream(input_device_index, stream_callback)
        self.opened_streams.append(st)
        return st

    def terminate(self) -> None:
        self.terminated = True


def _sample_wasapi_devices() -> list[dict]:
    return [
        {"index": 0, "name": "Headphones (XM5)", "hostApi": 2, "maxInputChannels": 0, "maxOutputChannels": 2, "defaultSampleRate": 48000.0, "isLoopbackDevice": False},
        {"index": 1, "name": "Headphones (XM5) Hands-Free", "hostApi": 2, "maxInputChannels": 0, "maxOutputChannels": 1, "defaultSampleRate": 16000.0, "isLoopbackDevice": False},
        {"index": 2, "name": "Headphones (XM5) Hands-Free [Loopback]", "hostApi": 2, "maxInputChannels": 1, "maxOutputChannels": 0, "defaultSampleRate": 16000.0, "isLoopbackDevice": True},
        {"index": 3, "name": "Headphones (XM5) [Loopback]", "hostApi": 2, "maxInputChannels": 2, "maxOutputChannels": 0, "defaultSampleRate": 48000.0, "isLoopbackDevice": True},
        {"index": 4, "name": "麦克风阵列 (Intel)", "hostApi": 2, "maxInputChannels": 2, "maxOutputChannels": 0, "defaultSampleRate": 48000.0, "isLoopbackDevice": False},
        {"index": 5, "name": "Headset (XM5 Hands-Free)", "hostApi": 2, "maxInputChannels": 1, "maxOutputChannels": 0, "defaultSampleRate": 16000.0, "isLoopbackDevice": False},
    ]


def _install_fake_pyaudio_module(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_mod = types.SimpleNamespace(paWASAPI=13, paInt16=8, paContinue=0, paComplete=1)
    monkeypatch.setattr(audio_capture.WindowsDualAudioSource, "_import_pyaudio_mod", lambda self: fake_mod)


def _pcm16_tone(channels: int, sample_rate: int, amp: float, duration_ms: int = 100) -> bytes:
    n = int(sample_rate * duration_ms / 1000)
    vals = np.full((n, channels), int(amp * 32767), dtype=np.int16)
    return vals.tobytes()


def test_match_wasapi_loopback_exact_before_substring() -> None:
    devices = _sample_wasapi_devices()
    loopbacks = [d for d in devices if d["isLoopbackDevice"]]
    # Hands-Free appears BEFORE Stereo in the list; exact match must pick index 3, not index 2.
    matched = match_wasapi_loopback(loopbacks, "Headphones (XM5)")
    assert matched is not None
    assert matched["index"] == 3

    matched_hf = match_wasapi_loopback(loopbacks, "Headphones (XM5) Hands-Free")
    assert matched_hf is not None
    assert matched_hf["index"] == 2


def test_resolve_loopback_targets_auto_dual_and_modes() -> None:
    devices = _sample_wasapi_devices()
    loopbacks = [d for d in devices if d["isLoopbackDevice"]]
    dual_defaults = WindowsDefaultEndpoints(
        console_output=AudioEndpointRef("ep_stereo", "Headphones (XM5)"),
        comm_output=AudioEndpointRef("ep_hf", "Headphones (XM5) Hands-Free"),
        console_input=AudioEndpointRef("ep_mic_arr", "麦克风阵列 (Intel)"),
        comm_input=AudioEndpointRef("ep_mic_hf", "Headset (XM5 Hands-Free)"),
    )

    auto_targets = resolve_loopback_targets(loopbacks, dual_defaults, "")
    assert [(t.role, t.device_info["index"]) for t in auto_targets] == [("console", 3), ("comm", 2)]

    same_defaults = WindowsDefaultEndpoints(
        console_output=AudioEndpointRef("ep_stereo", "Headphones (XM5)"),
        comm_output=AudioEndpointRef("ep_stereo", "Headphones (XM5)"),
    )
    dedup_targets = resolve_loopback_targets(loopbacks, same_defaults, "auto")
    assert len(dedup_targets) == 1
    assert dedup_targets[0].role == "console"

    comm_only = resolve_loopback_targets(loopbacks, dual_defaults, "communications")
    assert [(t.role, t.device_info["index"]) for t in comm_only] == [("comm", 2)]

    missing_manual = resolve_loopback_targets(loopbacks, dual_defaults, "USB Headset [Loopback]")
    assert missing_manual == []


def test_resolve_mic_target_manual_no_unintended_fallback() -> None:
    devices = _sample_wasapi_devices()
    mics = [d for d in devices if not d["isLoopbackDevice"] and d["maxInputChannels"] > 0]
    defaults = WindowsDefaultEndpoints(
        console_input=AudioEndpointRef("ep_mic_arr", "麦克风阵列 (Intel)"),
        comm_input=AudioEndpointRef("ep_mic_hf", "Headset (XM5 Hands-Free)"),
    )
    assert resolve_mic_target(mics, defaults, "Missing Mic", mics[0]) is None
    picked = resolve_mic_target(mics, defaults, "麦克风阵列 (Intel)", mics[1])
    assert picked is not None and picked[1]["index"] == 4


def test_windows_dual_audio_source_dual_arbiter_suppresses_console_during_comm_voice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_pyaudio_module(monkeypatch)
    devices = _sample_wasapi_devices()
    fake_pa = _FakePyAudio(devices, default_out=0, default_in=4)
    defaults = WindowsDefaultEndpoints(
        console_output=AudioEndpointRef("ep_stereo", "Headphones (XM5)"),
        comm_output=AudioEndpointRef("ep_hf", "Headphones (XM5) Hands-Free"),
        console_input=AudioEndpointRef("ep_mic_arr", "麦克风阵列 (Intel)"),
    )
    received: list[AudioChunk] = []
    src = audio_capture.WindowsDualAudioSource(
        AudioConfig(enable_mic=False, enable_loopback=True, vad_energy_threshold=0.01),
        pyaudio_factory=lambda: fake_pa,
        defaults_provider=lambda: defaults,
        watch_interval_sec=5.0,
    )
    src.start(received.append)
    try:
        assert len(fake_pa.opened_streams) == 2
        console_stream = next(s for s in fake_pa.opened_streams if s.device_idx == 3)
        comm_stream = next(s for s in fake_pa.opened_streams if s.device_idx == 2)

        # While comm carries speech, console chunks are suppressed (no duplicate ASR).
        comm_stream.callback(_pcm16_tone(1, 16000, 0.25), 1600, {}, 0)
        console_stream.callback(_pcm16_tone(2, 48000, 0.15), 4800, {}, 0)
        assert len(received) == 1
        assert received[0].channel == AudioChannel.REMOTE_LOOPBACK
        assert src.active_devices["remote_loopback"] == "Headphones (XM5) Hands-Free [Loopback]"
        assert src.active_devices["remote_loopback_standby"] == "Headphones (XM5) [Loopback]"

        # After comm silence exceeds hold window, console seamlessly takes over.
        src._comm_last_voiced_monotonic = time.monotonic() - 2.0
        console_stream.callback(_pcm16_tone(2, 48000, 0.2), 4800, {}, 0)
        assert len(received) == 2
        assert src.active_devices["remote_loopback"] == "Headphones (XM5) [Loopback]"
    finally:
        src.stop()
        assert fake_pa.terminated is True


def test_windows_dual_audio_source_watchdog_rebuilds_on_change_and_inactive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_pyaudio_module(monkeypatch)
    devices = _sample_wasapi_devices()
    created_pas: list[_FakePyAudio] = []
    state = {
        "defaults": WindowsDefaultEndpoints(
            console_output=AudioEndpointRef("ep_stereo", "Headphones (XM5)"),
            comm_output=AudioEndpointRef("ep_stereo", "Headphones (XM5)"),
            console_input=AudioEndpointRef("ep_mic_arr", "麦克风阵列 (Intel)"),
        )
    }
    notifications: list[tuple[dict[str, str], str]] = []
    changed_event = threading.Event()

    def _make_pa() -> _FakePyAudio:
        inst = _FakePyAudio(devices, default_out=0, default_in=4)
        created_pas.append(inst)
        return inst

    def _on_changed(devs: dict[str, str], warning: str) -> None:
        notifications.append((devs, warning))
        changed_event.set()

    src = audio_capture.WindowsDualAudioSource(
        AudioConfig(enable_mic=True, enable_loopback=True),
        on_devices_changed=_on_changed,
        pyaudio_factory=_make_pa,
        defaults_provider=lambda: state["defaults"],
        watch_interval_sec=0.05,
        rebuild_debounce_sec=0.0,
    )
    src.start(lambda _c: None)
    try:
        assert len(created_pas) == 1
        assert src.active_devices["remote_loopback"] == "Headphones (XM5) [Loopback]"

        # Wait a few ticks with unchanged defaults/active streams -> no rebuild!
        time.sleep(0.16)
        assert len(created_pas) == 1

        # Simulate default output switching to Hands-Free communication device
        state["defaults"] = WindowsDefaultEndpoints(
            console_output=AudioEndpointRef("ep_hf", "Headphones (XM5) Hands-Free"),
            comm_output=AudioEndpointRef("ep_hf", "Headphones (XM5) Hands-Free"),
            console_input=AudioEndpointRef("ep_mic_arr", "麦克风阵列 (Intel)"),
        )
        assert changed_event.wait(timeout=1.0)
        assert len(created_pas) >= 2
        assert created_pas[0].terminated is True
        assert src.active_devices["remote_loopback"] == "Headphones (XM5) Hands-Free [Loopback]"

        # Simulate disconnected stream -> watchdog rebuilds again
        changed_event.clear()
        prev_count = len(created_pas)
        created_pas[-1].opened_streams[0].set_active(False)
        time.sleep(0.2)
        assert len(created_pas) > prev_count
    finally:
        src.stop()
        assert src._watch_thread is None
        assert created_pas[-1].terminated is True


def test_windows_dual_audio_source_reload_and_missing_warning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _install_fake_pyaudio_module(monkeypatch)
    devices = _sample_wasapi_devices()
    defaults = WindowsDefaultEndpoints(
        console_output=AudioEndpointRef("ep_stereo", "Headphones (XM5)"),
        comm_output=AudioEndpointRef("ep_hf", "Headphones (XM5) Hands-Free"),
        console_input=AudioEndpointRef("ep_mic_arr", "麦克风阵列 (Intel)"),
    )
    src = audio_capture.WindowsDualAudioSource(
        AudioConfig(enable_mic=True, enable_loopback=True),
        pyaudio_factory=lambda: _FakePyAudio(devices, default_out=0, default_in=4),
        defaults_provider=lambda: defaults,
        watch_interval_sec=5.0,
    )
    src.start(lambda _c: None)
    try:
        updated = src.reload_devices(loopback_device_name="communications")
        assert updated["remote_loopback"] == "Headphones (XM5) Hands-Free [Loopback]"
        assert "remote_loopback_standby" not in updated

        missing = src.reload_devices(loopback_device_name="NonExistent Headset [Loopback]")
        assert "remote_loopback" not in missing
        assert "NonExistent Headset [Loopback]" in src.last_warning
    finally:
        src.stop()


def test_config_api_audio_device_preferences_and_hot_reload(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _StubReloadableAudio:
        def __init__(self) -> None:
            self.active_devices = {"local_mic": "麦克风阵列 (Intel)", "remote_loopback": "Headphones (XM5) [Loopback]"}
            self.last_warning = ""
            self.reload_calls: list[tuple[str | None, str | None]] = []

        def start(self, _cb) -> None:
            pass

        def stop(self) -> None:
            pass

        def set_on_devices_changed(self, _cb) -> None:
            pass

        def reload_devices(self, mic_device_name=None, loopback_device_name=None):
            self.reload_calls.append((mic_device_name, loopback_device_name))
            if loopback_device_name == "communications":
                self.active_devices["remote_loopback"] = "Headphones (XM5) Hands-Free [Loopback]"
            return dict(self.active_devices)

    stub_audio = _StubReloadableAudio()
    cfg_path = tmp_path / "config.yaml"
    cfg = AppConfig(
        storage=StorageConfig(
            db_path=str(tmp_path / "audio_pref.db"),
            export_dir=str(tmp_path / "exports"),
        )
    )
    container = AppContainer.create(config=cfg, config_path=cfg_path, audio_source=stub_audio)
    app = create_app(container=container)

    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(
        "src.api.routes_config.list_audio_devices",
        lambda: [
            audio_capture.AudioDeviceInfo(
                index=3,
                name="Headphones (XM5) [Loopback]",
                channels=2,
                sample_rate=48000,
                is_loopback=True,
            ),
            audio_capture.AudioDeviceInfo(
                index=4,
                name="麦克风阵列 (Intel)",
                channels=2,
                sample_rate=48000,
                is_loopback=False,
            ),
        ],
    )
    monkeypatch.setattr(
        "src.api.routes_config.get_windows_default_endpoints",
        lambda: WindowsDefaultEndpoints(
            console_output=AudioEndpointRef("ep1", "Headphones (XM5)"),
            comm_output=AudioEndpointRef("ep2", "Headphones (XM5) Hands-Free"),
        ),
    )

    with TestClient(app) as client:
        # Backward compatibility: /api/config["audio"] keeps exact 2-key shape.
        cfg_json = client.get("/api/config").json()
        assert cfg_json["audio"] == {"enable_mic": True, "enable_loopback": True}
        assert cfg_json["audio_device_preferences"] == {
            "mic_device_name": "",
            "loopback_device_name": "",
        }

        dev_json = client.get("/api/config/audio-devices").json()
        assert len(dev_json["devices"]) == 2
        assert dev_json["defaults"]["comm_output"]["name"] == "Headphones (XM5) Hands-Free"
        assert dev_json["selected"]["loopback_device_name"] == ""

        start_resp = client.post("/api/meetings/start", json={"title": "耳机热切测试"})
        assert start_resp.status_code == 200
        assert start_resp.json()["audio_channels"] == {"enable_mic": True, "enable_loopback": True}
        meeting_id = start_resp.json()["meeting"]["meeting_id"]

        put_resp = client.put(
            "/api/config/audio",
            json={"mic_device_name": "麦克风阵列 (Intel)", "loopback_device_name": "communications"},
        )
        assert put_resp.status_code == 200
        assert put_resp.json()["mic_device_name"] == "麦克风阵列 (Intel)"
        assert put_resp.json()["loopback_device_name"] == "communications"
        assert stub_audio.reload_calls == [("麦克风阵列 (Intel)", "communications")]
        assert cfg_path.exists()

        assert client.post("/api/meetings/stop", json={"meeting_id": meeting_id}).status_code == 200


def test_qa_voice_recorder_standalone_uses_audio_config(monkeypatch: pytest.MonkeyPatch) -> None:
    captured_cfgs: list[AudioConfig] = []

    class _DummySrc:
        def __init__(self, cfg: AudioConfig) -> None:
            captured_cfgs.append(cfg)
            self.stopped = False

        def start(self, on_chunk) -> None:
            on_chunk(
                AudioChunk(
                    channel=AudioChannel.REMOTE_LOOPBACK,
                    samples=np.full(4800, 0.2, dtype=np.float32),
                    sample_rate=16000,
                    timestamp_ms=0,
                    rms_energy=0.2,
                )
            )

        def stop(self) -> None:
            self.stopped = True

    monkeypatch.setattr("src.core.qa_voice_recorder.create_audio_source", lambda cfg: _DummySrc(cfg))
    cfg = AudioConfig(mic_device_name="MicA", loopback_device_name="communications")
    recorder = QaVoiceRecorder(target_sample_rate=16000, audio_config=cfg)
    info = recorder.start(pipeline=None, channel=AudioChannel.REMOTE_LOOPBACK)
    assert info["mode"] == "standalone_stream"
    assert len(captured_cfgs) == 1
    assert captured_cfgs[0].loopback_device_name == "communications"
    assert captured_cfgs[0].enable_mic is False
    assert captured_cfgs[0].enable_loopback is True
    recorder.cancel()
