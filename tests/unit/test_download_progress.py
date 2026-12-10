"""Targeted unit & API tests for download progress tracking and ONNX model downloader."""

from __future__ import annotations

import io
import tarfile
from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from src.api.container import AppContainer
from src.api.server import create_app
from src.shared.config import ASRConfig, AppConfig, SpeakerConfig, StorageConfig
from src.shared.download_progress import DownloadProgressTracker
from src.shared.model_manager import ModelDownloadManager, SENSEVOICE_DIR_NAME


def test_download_progress_tracker_lifecycle_and_mirror_reset() -> None:
    """Verify byte accumulation, speed, ETA, mirror reset, extracting phase, and completion."""
    now = 100.0

    def _clock() -> float:
        return now

    tracker = DownloadProgressTracker(clock=_clock)
    assert tracker.snapshot()["phase"] == "idle"
    assert tracker.snapshot()["active"] is False

    tracker.start(total_items=2, stage_message="准备下载 2 个模型...")
    tracker.begin_item("model_a.tar.bz2", total_bytes=1000, stage_message="正在下载 [1/2] model_a")

    now = 100.5
    tracker.advance_bytes(250)
    snap = tracker.snapshot()
    assert snap["active"] is True
    assert snap["phase"] == "downloading"
    assert snap["downloaded_bytes"] == 250
    assert snap["total_bytes"] == 1000
    assert snap["percent"] == 25.0
    assert snap["speed_bps"] == 500.0
    assert snap["eta_seconds"] == 1.5

    # Simulate mirror fallback reset
    now = 101.0
    tracker.reset_current_item(total_bytes=1000, stage_message="切换备用镜像重试")
    reset_snap = tracker.snapshot()
    assert reset_snap["downloaded_bytes"] == 0
    assert reset_snap["percent"] == 0.0
    assert reset_snap["speed_bps"] == 0.0

    now = 102.0
    tracker.advance_bytes(1000)
    assert tracker.snapshot()["percent"] == 100.0

    tracker.set_phase("extracting", stage_message="正在解压...", percent=100.0)
    assert tracker.snapshot()["phase"] == "extracting"
    assert tracker.snapshot()["speed_bps"] == 0.0

    tracker.complete_item("已完成 [1/2]")
    assert tracker.snapshot()["completed_items"] == 1

    tracker.finish("全部模型就绪")
    done = tracker.snapshot()
    assert done["active"] is False
    assert done["phase"] == "completed"
    assert done["completed_items"] == 2
    assert done["percent"] == 100.0


def test_download_progress_tracker_absolute_bytes_and_fail() -> None:
    """Verify absolute cache-size polling mode and failure transition."""
    now = 10.0
    tracker = DownloadProgressTracker(clock=lambda: now)
    tracker.start(total_items=2, stage_message="准备下载 GPU 模型")
    tracker.begin_item("Paraformer-zh", stage_message="下载中")

    now = 11.0
    tracker.set_absolute_bytes(2048)
    snap = tracker.snapshot()
    assert snap["downloaded_bytes"] == 2048
    assert snap["total_bytes"] is None
    assert snap["percent"] is None
    assert snap["speed_bps"] == 2048.0

    tracker.fail("网络超时")
    failed = tracker.snapshot()
    assert failed["active"] is False
    assert failed["phase"] == "failed"
    assert failed["stage_message"] == "网络超时"


def _build_dummy_sensevoice_tar_bz2() -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:bz2") as tf:
        for rel, data in (
            (f"{SENSEVOICE_DIR_NAME}/model.int8.onnx", b"fake-onnx-weights" * 32),
            (f"{SENSEVOICE_DIR_NAME}/tokens.txt", b"a 0\nb 1\n"),
        ):
            info = tarfile.TarInfo(name=rel)
            info.size = len(data)
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def test_model_download_manager_streams_progress_and_handles_mirror_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify ModelDownloadManager tracks bytes across mirror retry, extraction, and completion."""
    tar_payload = _build_dummy_sensevoice_tar_bz2()
    spk_payload = b"speaker-onnx-bytes" * 16
    vad_payload = b"vad-onnx-bytes" * 8

    payload_map = {
        "https://mirror1.invalid/asr.tar.bz2": RuntimeError("mirror1 timeout"),
        "https://mirror2.example/asr.tar.bz2": tar_payload,
        "https://mirror.example/spk.onnx": spk_payload,
        "https://mirror.example/vad.onnx": vad_payload,
    }

    observed_snapshots: list[dict] = []
    mgr = ModelDownloadManager()

    class _FakeStreamResp:
        def __init__(self, body: bytes) -> None:
            self._body = body
            self.headers = {"content-length": str(len(body))}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def raise_for_status(self) -> None:
            return None

        def iter_bytes(self, chunk_size: int = 65536):
            mid = max(1, len(self._body) // 2)
            for chunk in (self._body[:mid], self._body[mid:]):
                if chunk:
                    yield chunk
                    observed_snapshots.append(mgr.get_progress())

    class _FakeClient:
        def __init__(self, *args, **kwargs) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def stream(self, method: str, url: str):
            target = payload_map[url]
            if isinstance(target, Exception):
                raise target
            return _FakeStreamResp(target)

    monkeypatch.setattr("src.shared.model_manager.httpx.Client", _FakeClient)

    asr_dir = tmp_path / "models" / SENSEVOICE_DIR_NAME
    spk_path = tmp_path / "models" / "speaker.onnx"
    vad_path = tmp_path / "models" / "silero_vad.onnx"

    status = mgr.download_missing(
        asr_dir=asr_dir,
        speaker_model_path=spk_path,
        vad_model_path=vad_path,
        asr_urls=("https://mirror1.invalid/asr.tar.bz2", "https://mirror2.example/asr.tar.bz2"),
        speaker_urls=("https://mirror.example/spk.onnx",),
        vad_urls=("https://mirror.example/vad.onnx",),
    )

    assert status.asr_ready is True
    assert status.speaker_ready is True
    assert status.vad_ready is True
    assert mgr.downloading is False
    assert len(observed_snapshots) >= 3
    assert any(s["total_items"] == 3 and s["total_bytes"] == len(tar_payload) for s in observed_snapshots)

    final_snap = mgr.get_progress()
    assert final_snap["active"] is False
    assert final_snap["phase"] == "completed"
    assert final_snap["completed_items"] == 3
    assert final_snap["percent"] == 100.0


def test_models_status_and_download_endpoints_expose_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify /api/config, /api/config/models/status, and /models/download include progress payloads."""
    cfg = AppConfig(
        storage=StorageConfig(db_path=str(tmp_path / "models_api.db")),
        asr=ASRConfig(
            sherpa_model_dir=str(tmp_path / "models" / SENSEVOICE_DIR_NAME),
            silero_vad_model=str(tmp_path / "models" / "silero_vad.onnx"),
        ),
        speaker=SpeakerConfig(sherpa_speaker_model=str(tmp_path / "models" / "spk.onnx")),
    )
    container = AppContainer.create(config=cfg, config_path=tmp_path / "config.yaml")
    app = create_app(container=container)

    monkeypatch.setattr(container.model_downloader, "download_missing", lambda *a, **kw: None)

    with TestClient(app) as client:
        cfg_resp = client.get("/api/config")
        assert cfg_resp.status_code == 200
        assert "progress" in cfg_resp.json()["models"]

        st_resp = client.get("/api/config/models/status")
        assert st_resp.status_code == 200
        st_json = st_resp.json()
        assert st_json["progress"]["phase"] == "idle"

        dl_resp = client.post("/api/config/models/download")
        assert dl_resp.status_code == 200
        dl_json = dl_resp.json()
        assert dl_json["started"] is True
        assert "progress" in dl_json
