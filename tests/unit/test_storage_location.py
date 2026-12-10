"""Targeted tests for custom data storage location, WAL-safe migration, and API hot-switch."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sys
from fastapi.testclient import TestClient
import pytest
import yaml

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.api.container import AppContainer
from src.api.server import create_app
from src.core.storage_migrator import migrate_data_directory, validate_target_directory
from src.shared import paths
from src.shared.config import load_config, save_config
from src.shared.models import MeetingSession, MeetingStatus


def test_custom_data_dir_pointer_and_portable_save(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    default_dir = tmp_path / "default_root"
    custom_dir = tmp_path / "custom_root"
    default_dir.mkdir()

    monkeypatch.delenv("TXHY_DATA_DIR", raising=False)
    monkeypatch.delenv("TXHY_CONFIG_PATH", raising=False)
    monkeypatch.setenv("TXHY_BOOTSTRAP_DIR", str(default_dir))
    monkeypatch.delattr(sys, "frozen", raising=False)

    assert paths.get_data_root() == default_dir.resolve()
    cfg = load_config()
    cfg.llm.profiles["openai_default"].api_key = "sk-test-portable"
    saved_cfg_path = save_config(cfg)
    assert saved_cfg_path == default_dir.resolve() / "config.yaml"

    written = yaml.safe_load(saved_cfg_path.read_text(encoding="utf-8"))
    assert written["storage"]["db_path"] == "data/meetings.db"
    assert written["asr"]["silero_vad_model"] == "models/silero_vad.onnx"

    paths.save_custom_data_dir(custom_dir)
    assert paths.get_data_location_file().is_file()
    assert paths.get_data_root() == custom_dir.resolve()

    paths.save_custom_data_dir(None)
    assert not paths.get_data_location_file().exists()
    assert paths.get_data_root() == default_dir.resolve()


def test_migrate_data_directory_copies_db_exports_models_and_rejects_nested(tmp_path: Path) -> None:
    src_dir = tmp_path / "src_data"
    dst_dir = tmp_path / "dst_data"
    (src_dir / "data" / "exports").mkdir(parents=True)
    (src_dir / "models").mkdir(parents=True)

    # Write config with old absolute path to ensure migration rewrites it portably
    (src_dir / "config.yaml").write_text(
        yaml.safe_dump(
            {
                "storage": {
                    "db_path": str(src_dir / "data" / "meetings.db"),
                    "export_dir": str(src_dir / "data" / "exports"),
                },
                "asr": {"silero_vad_model": str(src_dir / "models" / "silero_vad.onnx")},
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    repo = SqliteStorageRepo(src_dir / "data" / "meetings.db")
    repo.initialize()
    repo.create_meeting(
        MeetingSession(
            meeting_id="mtg-mig-1",
            title="迁移测试会议",
            status=MeetingStatus.ENDED,
            started_at=datetime.now(timezone.utc).isoformat(),
            ended_at=datetime.now(timezone.utc).isoformat(),
        )
    )
    repo.close()

    (src_dir / "data" / "exports" / "mtg-mig-1.md").write_text("# 迁移测试会议", encoding="utf-8")
    (src_dir / "models" / "silero_vad.onnx").write_bytes(b"onnx-dummy-bytes")

    with pytest.raises(ValueError, match="父子包含关系"):
        validate_target_directory(src_dir, src_dir / "nested", migrate_existing=True)

    res = migrate_data_directory(src_dir, dst_dir, migrate_existing=True)
    assert res.migrated_existing is True
    assert res.copied_files >= 4

    migrated_cfg = yaml.safe_load((dst_dir / "config.yaml").read_text(encoding="utf-8"))
    assert migrated_cfg["storage"]["db_path"] == "data/meetings.db"
    assert migrated_cfg["asr"]["silero_vad_model"] == "models/silero_vad.onnx"
    assert (dst_dir / "data" / "exports" / "mtg-mig-1.md").read_text(encoding="utf-8") == "# 迁移测试会议"
    assert (dst_dir / "models" / "silero_vad.onnx").read_bytes() == b"onnx-dummy-bytes"

    migrated_repo = SqliteStorageRepo(dst_dir / "data" / "meetings.db")
    migrated_repo.initialize()
    try:
        loaded = migrated_repo.get_meeting("mtg-mig-1")
        assert loaded is not None
        assert loaded.title == "迁移测试会议"
    finally:
        migrated_repo.close()

    # Original files remain intact as backup
    assert (src_dir / "data" / "meetings.db").is_file()


def test_api_storage_switch_migrates_live_data_and_blocks_while_running(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle_dir = tmp_path / "bundle"
    default_dir = tmp_path / "default_dir"
    custom_dir = tmp_path / "custom_dir"
    (bundle_dir / "web").mkdir(parents=True)
    (bundle_dir / "web" / "index.html").write_text("<html><body>ok</body></html>", encoding="utf-8")
    (bundle_dir / "config.example.yaml").write_text(
        Path("config.example.yaml").read_text(encoding="utf-8"),
        encoding="utf-8",
    )
    default_dir.mkdir()

    monkeypatch.delenv("TXHY_DATA_DIR", raising=False)
    monkeypatch.delenv("TXHY_CONFIG_PATH", raising=False)
    monkeypatch.setenv("TXHY_BOOTSTRAP_DIR", str(default_dir))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle_dir), raising=False)

    container = AppContainer.create()
    app = create_app(container=container)

    session = MeetingSession(
        meeting_id="mtg-live-mig",
        title="待迁移会议",
        status=MeetingStatus.ENDED,
        started_at=datetime.now(timezone.utc).isoformat(),
        ended_at=datetime.now(timezone.utc).isoformat(),
    )
    container.repo.create_meeting(session)
    (default_dir / "models").mkdir(parents=True, exist_ok=True)
    (default_dir / "models" / "silero_vad.onnx").write_bytes(b"vad-model-data")

    with TestClient(app) as client:
        init_cfg = client.get("/api/config").json()
        assert init_cfg["storage"]["is_custom"] is False
        assert Path(init_cfg["storage"]["data_dir"]) == default_dir.resolve()
        assert init_cfg["models"]["vad_ready"] is True

        # Active meeting must block directory switch with 409
        app.state.container.pipeline._active_session = session
        blocked = client.put(
            "/api/config/storage",
            json={"data_dir": str(custom_dir), "migrate_existing": True},
        )
        assert blocked.status_code == 409
        app.state.container.pipeline._active_session = None

        # Perform migration switch
        switched = client.put(
            "/api/config/storage",
            json={"data_dir": str(custom_dir), "migrate_existing": True},
        )
        assert switched.status_code == 200
        payload = switched.json()
        assert payload["ok"] is True
        assert payload["is_custom"] is True
        assert payload["migrated_existing"] is True
        assert Path(payload["data_dir"]) == custom_dir.resolve()

        # Meetings & models & config are immediately served from custom_dir
        meetings_resp = client.get("/api/meetings")
        assert meetings_resp.status_code == 200
        ids = [m["meeting_id"] for m in meetings_resp.json()["meetings"]]
        assert "mtg-live-mig" in ids

        after_cfg = client.get("/api/config").json()
        assert after_cfg["storage"]["is_custom"] is True
        assert Path(after_cfg["storage"]["data_dir"]) == custom_dir.resolve()
        assert after_cfg["models"]["vad_ready"] is True

        mcp_resp = client.get("/api/config/mcp").json()
        assert Path(mcp_resp["project_root"]) == custom_dir.resolve()

        # Reset back to default without migrating
        reset_resp = client.put(
            "/api/config/storage",
            json={"data_dir": "", "migrate_existing": False, "reset_to_default": True},
        )
        assert reset_resp.status_code == 200
        assert reset_resp.json()["is_custom"] is False
        assert not paths.get_data_location_file().exists()
