"""Targeted tests for desktop path isolation, CLI flags, frozen config API, and graceful shutdown."""

from __future__ import annotations

from pathlib import Path
import sys
from fastapi.testclient import TestClient
import pytest

from main import build_arg_parser
from src.api.container import AppContainer
from src.api.server import create_app
from src.shared import paths
from src.shared.config import AppConfig, StorageConfig, load_config


def test_source_mode_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TXHY_DATA_DIR", raising=False)
    monkeypatch.delenv("TXHY_CONFIG_PATH", raising=False)
    monkeypatch.delattr(sys, "frozen", raising=False)

    assert paths.is_frozen() is False
    assert paths.is_isolated_data_mode() is False
    assert paths.get_bundle_root() == paths.get_source_root()
    assert paths.get_data_root() == paths.get_source_root()
    assert paths.resolve_config_path() == Path("config.yaml")


def test_frozen_mode_separates_bundle_and_appdata(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle_dir = tmp_path / "bundle_meipass"
    appdata_dir = tmp_path / "roaming_appdata"
    bundle_dir.mkdir()
    appdata_dir.mkdir()

    monkeypatch.delenv("TXHY_DATA_DIR", raising=False)
    monkeypatch.setenv("APPDATA", str(appdata_dir))
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle_dir), raising=False)

    assert paths.is_frozen() is True
    assert paths.is_isolated_data_mode() is True
    assert paths.get_bundle_root() == bundle_dir
    assert paths.get_data_root() == appdata_dir / paths.APP_DATA_DIR_NAME
    assert paths.resolve_config_path() == appdata_dir / paths.APP_DATA_DIR_NAME / "config.yaml"


def test_isolated_first_run_copies_example_and_rebases_paths(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "user_data"
    monkeypatch.setenv("TXHY_DATA_DIR", str(data_dir))
    monkeypatch.delenv("TXHY_CONFIG_PATH", raising=False)
    monkeypatch.delattr(sys, "frozen", raising=False)

    cfg = load_config()
    copied_cfg = data_dir / "config.yaml"
    assert copied_cfg.is_file()
    assert cfg.llm.profiles["openai_default"].api_key == ""
    assert Path(cfg.storage.db_path) == data_dir / "data" / "meetings.db"
    assert Path(cfg.storage.export_dir) == data_dir / "data" / "exports"
    assert Path(cfg.asr.sherpa_model_dir).parent == data_dir / "models"
    assert Path(cfg.asr.silero_vad_model) == data_dir / "models" / "silero_vad.onnx"
    assert Path(cfg.speaker.sherpa_speaker_model).parent == data_dir / "models"


def test_frozen_api_endpoints_and_graceful_shutdown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bundle_dir = tmp_path / "bundle"
    data_dir = tmp_path / "data"
    (bundle_dir / "web").mkdir(parents=True)
    (bundle_dir / "web" / "index.html").write_text("<html><body>ok</body></html>", encoding="utf-8")
    data_dir.mkdir()

    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle_dir), raising=False)
    monkeypatch.setenv("TXHY_DATA_DIR", str(data_dir))
    monkeypatch.setenv("TXHY_SHUTDOWN_TOKEN", "secret-desktop-token")

    cfg = AppConfig(
        storage=StorageConfig(
            db_path=str(data_dir / "meetings.db"),
            export_dir=str(data_dir / "exports"),
        )
    )
    container = AppContainer.create(config=cfg)
    app = create_app(container=container)

    shutdown_called = {"value": False}
    app.state.request_shutdown = lambda: shutdown_called.__setitem__("value", True)

    with TestClient(app) as client:
        cfg_resp = client.get("/api/config")
        assert cfg_resp.status_code == 200
        assert cfg_resp.json()["capabilities"]["is_frozen"] is True

        mcp_resp = client.get("/api/config/mcp")
        assert mcp_resp.status_code == 200
        mcp_payload = mcp_resp.json()
        assert mcp_payload["stdio_command"] == sys.executable
        assert mcp_payload["stdio_args"] == ["--mcp-stdio"]
        assert mcp_payload["project_root"] == str(data_dir.resolve())

        gpu_resp = client.get("/api/config/gpu/install-script")
        assert gpu_resp.status_code == 400

        denied = client.post("/api/system/shutdown")
        assert denied.status_code == 403
        assert shutdown_called["value"] is False

        allowed = client.post(
            "/api/system/shutdown",
            headers={"X-Shutdown-Token": "secret-desktop-token"},
        )
        assert allowed.status_code == 200
        assert allowed.json() == {"ok": True}
        assert shutdown_called["value"] is True


def test_main_arg_parser_flags() -> None:
    parser = build_arg_parser()
    args = parser.parse_args(["--host", "127.0.0.1", "--port", "9988", "--mcp-stdio"])
    assert args.host == "127.0.0.1"
    assert args.port == 9988
    assert args.mcp_stdio is True


def test_installer_nsi_preserves_previous_install_dir() -> None:
    nsi_path = Path(__file__).resolve().parents[2] / "build" / "installer.nsi"
    content = nsi_path.read_text(encoding="utf-8")

    assert '!include "FileFunc.nsh"' in content
    on_init_start = content.index("Function .onInit")
    on_init_end = content.index("FunctionEnd", on_init_start)
    on_init_body = content[on_init_start:on_init_end]

    # Must switch to 64-bit registry view before reading InstallLocation / UninstallString
    assert "SetRegView 64" in on_init_body
    assert on_init_body.index("SetRegView 64") < on_init_body.index('ReadRegStr $0 HKLM "${UNINST_REG_KEY}" "InstallLocation"')
    assert '${GetOptions} $0 "/D=" $1' in on_init_body
    assert 'ReadRegStr $1 HKLM "${UNINST_REG_KEY}" "UninstallString"' in on_init_body
    assert "StrCpy $INSTDIR $0" in on_init_body

    # Silent upgrade restart must run from $INSTDIR rather than $INSTDIR\backend
    silent_block_idx = content.index("${If} ${Silent}\n    Exec")
    set_out_idx = content.rindex('SetOutPath "$INSTDIR"', 0, silent_block_idx)
    assert set_out_idx < silent_block_idx
    assert 'Exec \'"$INSTDIR\\${PRODUCT_EXE}"\'' in content
