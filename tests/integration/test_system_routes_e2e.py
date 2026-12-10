"""Integration test for /api/system app-info, release-notes and update-check endpoints."""

from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np
import pytest

from src.api.container import AppContainer
from src.api.server import create_app
from src.core.app_update import AppUpdateChecker, UpdateCheckError
from src.core.speech_gate import SileroSpeechGate
from src.shared.config import AppConfig, ASRConfig, StorageConfig
from src.shared.version import ENV_APP_VERSION


class _NoopAudioSource:
    def start(self, on_chunk) -> None:  # noqa: ANN001 - protocol signature
        return None

    def stop(self) -> None:
        return None


class _NoopASR:
    def transcribe(self, samples: np.ndarray, sample_rate: int) -> str:
        return ""


class _NoopEmbedding:
    def extract_embedding(self, samples: np.ndarray, sample_rate: int):
        return None


class _ScriptedSource:
    def __init__(self) -> None:
        self.payload: dict = {}
        self.error: Exception | None = None

    async def fetch_latest(self) -> dict:
        if self.error:
            raise self.error
        return self.payload


def test_system_routes_end_to_end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_APP_VERSION, "v0.1.0")
    cfg = AppConfig(
        storage=StorageConfig(db_path=str(tmp_path / "sys.db"), export_dir=str(tmp_path / "exports")),
        asr=ASRConfig(enable_speech_gate=False),
    )
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        audio_source=_NoopAudioSource(),
        asr_engine=_NoopASR(),
        embedding_engine=_NoopEmbedding(),
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )
    source = _ScriptedSource()
    app = create_app(container=container, update_checker=AppUpdateChecker(source, "0.1.0"))

    with TestClient(app) as client:
        info = client.get("/api/system/app-info").json()
        assert info["version"] == "0.1.0"
        assert info["releases_url"].endswith("/releases")

        notes = client.get("/api/system/release-notes").json()
        assert notes["version"] == "0.1.0"
        assert "v0.1.0" in notes["content"]

        source.payload = {
            "tag_name": "v0.3.0",
            "body": "### v0.3.0",
            "html_url": "https://github.com/o/r/releases/tag/v0.3.0",
            "assets": [{"name": "X-v0.3.0-windows-amd64-installer.exe", "browser_download_url": "https://x/i", "size": 7}],
        }
        resp = client.get("/api/system/update/check")
        assert resp.status_code == 200
        body = resp.json()
        assert body["has_update"] is True and body["latest_version"] == "0.3.0"
        assert body["asset_url"] == "https://x/i"

        source.error = UpdateCheckError("GitHub API 访问频率受限，请稍后再试", 429)
        resp = client.get("/api/system/update/check")
        assert resp.status_code == 429
        assert "频率受限" in resp.json()["detail"]

        source.error = RuntimeError("boom")
        resp = client.get("/api/system/update/check")
        assert resp.status_code == 502

        # Existing health endpoint must remain intact alongside the new system router.
        assert client.get("/health").json() == {"status": "ok"}
