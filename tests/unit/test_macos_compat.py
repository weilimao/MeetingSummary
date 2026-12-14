"""Targeted tests for macOS compatibility across paths, audio capture, config API, and packaging."""

from __future__ import annotations

from pathlib import Path
import sys
import types

from fastapi.testclient import TestClient
import numpy as np
import pytest

from src.api.container import AppContainer
from src.api.server import create_app
from src.core import audio_capture, audio_capture_mac
from src.core.app_update import select_installer_asset
from src.shared import paths
from src.shared.config import AppConfig, AudioConfig, StorageConfig
from src.shared.models import AudioChannel


def test_paths_darwin_frozen_uses_library_application_support(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_home = tmp_path / "mac_home"
    bundle_dir = tmp_path / "mac_bundle"
    fake_home.mkdir()
    bundle_dir.mkdir()

    monkeypatch.delenv("TXHY_DATA_DIR", raising=False)
    monkeypatch.delenv("TXHY_BOOTSTRAP_DIR", raising=False)
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle_dir), raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    expected = fake_home / "Library" / "Application Support" / paths.APP_DATA_DIR_NAME
    assert paths.get_default_data_root() == expected
    assert paths.get_data_root() == expected
    assert paths.resolve_config_path() == expected / "config.yaml"


def test_create_audio_source_dispatches_by_platform(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = AudioConfig()
    monkeypatch.setattr(sys, "platform", "win32")
    win_src = audio_capture.create_audio_source(cfg)
    assert isinstance(win_src, audio_capture.WindowsDualAudioSource)

    monkeypatch.setattr(sys, "platform", "darwin")
    mac_src = audio_capture.create_audio_source(cfg)
    assert isinstance(mac_src, audio_capture_mac.MacOSDualAudioSource)


def test_macos_device_resolution_and_virtual_loopback() -> None:
    devices = [
        {"name": "MacBook Pro Microphone", "max_input_channels": 1, "default_samplerate": 48000},
        {"name": "BlackHole 2ch", "max_input_channels": 2, "default_samplerate": 48000},
        {"name": "Built-in Output", "max_input_channels": 0, "default_samplerate": 48000},
    ]
    assert audio_capture_mac.is_virtual_loopback_name("BlackHole 2ch") is True
    assert audio_capture_mac.is_virtual_loopback_name("MacBook Pro Microphone") is False

    mic = audio_capture_mac.resolve_macos_mic_device(devices, default_input_idx=1)
    assert mic is not None and mic["name"] == "MacBook Pro Microphone"

    loopback = audio_capture_mac.resolve_macos_loopback_device(devices)
    assert loopback is not None and loopback["name"] == "BlackHole 2ch"


def test_macos_dual_audio_source_with_fake_sounddevice(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_devices = [
        {"name": "MacBook Pro Microphone", "max_input_channels": 1, "default_samplerate": 16000},
        {"name": "BlackHole 2ch", "max_input_channels": 2, "default_samplerate": 16000},
    ]
    opened_devices: list[int] = []

    class FakeStream:
        def __init__(self, device: int, callback, **_kwargs) -> None:
            self.device = device
            self.callback = callback
            self.stopped = False
            opened_devices.append(device)

        def start(self) -> None:
            pcm = (np.ones((320, 1 if self.device == 0 else 2), dtype=np.int16) * 2000).tobytes()
            self.callback(pcm, 320, None, None)

        def stop(self) -> None:
            self.stopped = True

        def close(self) -> None:
            pass

    fake_sd = types.SimpleNamespace(
        default=types.SimpleNamespace(device=(0, 1)),
        query_devices=lambda: fake_devices,
        RawInputStream=lambda **kw: FakeStream(**kw),
    )

    monkeypatch.setattr(audio_capture_mac, "is_macos_process_tap_supported", lambda: False)
    monkeypatch.setattr(audio_capture_mac, "_import_sounddevice", lambda: fake_sd)

    received = []
    src = audio_capture_mac.MacOSDualAudioSource(AudioConfig(enable_mic=True, enable_loopback=True))
    src.start(received.append)
    try:
        assert opened_devices == [1, 0]
        assert src.active_devices == {
            AudioChannel.REMOTE_LOOPBACK.value: "BlackHole 2ch",
            AudioChannel.LOCAL_MIC.value: "MacBook Pro Microphone",
        }
        channels_seen = {c.channel for c in received}
        assert channels_seen == {AudioChannel.LOCAL_MIC, AudioChannel.REMOTE_LOOPBACK}

        # Dynamic toggle off & back on
        src.set_channel_enabled(AudioChannel.REMOTE_LOOPBACK, False)
        assert AudioChannel.REMOTE_LOOPBACK.value not in src.active_devices
        src.set_channel_enabled(AudioChannel.REMOTE_LOOPBACK, True)
        assert src.active_devices[AudioChannel.REMOTE_LOOPBACK.value] == "BlackHole 2ch"
    finally:
        src.stop()
        assert src.active_devices == {}


def test_app_update_select_installer_asset_darwin() -> None:
    assets = [
        {"name": "TXHYMeetingSummary-v0.2.0-windows-amd64-installer.exe", "browser_download_url": "https://x/win"},
        {"name": "TXHYMeetingSummary-v0.2.0-darwin-amd64.dmg", "browser_download_url": "https://x/mac-x64"},
        {"name": "TXHYMeetingSummary-v0.2.0-darwin-arm64.dmg", "browser_download_url": "https://x/mac-arm64"},
    ]
    picked_arm = select_installer_asset(assets, arch="arm64", platform_name="darwin")
    assert picked_arm is not None and picked_arm["browser_download_url"] == "https://x/mac-arm64"

    picked_amd = select_installer_asset(assets, arch="amd64", platform_name="darwin")
    assert picked_amd is not None and picked_amd["browser_download_url"] == "https://x/mac-x64"

    assert select_installer_asset(assets[:1], arch="arm64", platform_name="darwin") is None


def test_routes_config_darwin_capabilities_devices_and_browse(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    monkeypatch.setenv("TXHY_DATA_DIR", str(data_dir))
    monkeypatch.setattr(sys, "platform", "darwin")

    cfg = AppConfig(
        storage=StorageConfig(
            db_path=str(data_dir / "meetings.db"),
            export_dir=str(data_dir / "exports"),
        )
    )
    container = AppContainer.create(config=cfg)
    app = create_app(container=container)

    monkeypatch.setattr(
        "src.api.routes_config.list_audio_devices",
        lambda: [
            audio_capture.AudioDeviceInfo(
                index=-100,
                name="系统音频直采 (CoreAudio Process Tap)",
                channels=2,
                sample_rate=16000,
                is_loopback=True,
            ),
            audio_capture.AudioDeviceInfo(
                index=0,
                name="MacBook Pro Microphone",
                channels=1,
                sample_rate=48000,
                is_loopback=False,
            ),
        ],
    )
    monkeypatch.setattr(
        "src.api.routes_config._open_macos_folder_dialog",
        lambda _initial: str(tmp_path / "picked_dir"),
    )

    with TestClient(app) as client:
        cfg_resp = client.get("/api/config")
        assert cfg_resp.status_code == 200
        caps = cfg_resp.json()["capabilities"]
        assert caps["platform"] == "darwin"
        assert caps["cuda_supported"] is False

        dev_resp = client.get("/api/config/audio-devices")
        assert dev_resp.status_code == 200
        assert len(dev_resp.json()["devices"]) == 2
        assert dev_resp.json()["devices"][0]["is_loopback"] is True

        browse_resp = client.post("/api/config/storage/browse", json={"initial_dir": str(data_dir)})
        assert browse_resp.status_code == 200
        assert browse_resp.json()["cancelled"] is False
        assert browse_resp.json()["path"] == str(tmp_path / "picked_dir")

        gpu_script_resp = client.get("/api/config/gpu/install-script")
        assert gpu_script_resp.status_code == 400

        mode_resp = client.put("/api/config/runtime-mode", json={"mode": "gpu_large"})
        assert mode_resp.status_code == 400


def test_build_macos_script_and_ci_workflow() -> None:
    root = Path(__file__).resolve().parents[2]
    script_bytes = (root / "scripts" / "build_macos.sh").read_bytes()
    assert b"\r\n" not in script_bytes
    assert b"Contents/Resources/backend" in script_bytes

    workflow_text = (root / ".github" / "workflows" / "build.yml").read_text(encoding="utf-8")
    assert "build-macos:" in workflow_text
    assert "runs-on: macos-latest" in workflow_text
    assert "needs: [build-windows, build-macos]" in workflow_text
