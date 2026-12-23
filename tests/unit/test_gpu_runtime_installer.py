"""Targeted unit and API tests for managed external GPU runtime installer and routes."""

from __future__ import annotations

import json
from pathlib import Path
import sys
import zipfile
from fastapi.testclient import TestClient
import pytest

from src.api.container import AppContainer
from src.api.server import create_app
from src.shared.config import AppConfig, StorageConfig
from src.shared.gpu_runtime_installer import (
    GpuRuntimeInstaller,
    _safe_extract_zip,
    inspect_gpu_runtime,
    patch_embeddable_pth,
)
from src.shared.gpu_runtime_paths import (
    GPU_RUNTIME_MARKER_FILENAME,
    check_runtime_path_health,
    get_gpu_manifest_path,
    get_gpu_marker_path,
    get_gpu_python_exe,
    save_custom_gpu_runtime_dir,
)


def _isolate_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    bootstrap_dir = tmp_path / "bootstrap"
    data_dir = tmp_path / "data"
    bootstrap_dir.mkdir(parents=True, exist_ok=True)
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("TXHY_BOOTSTRAP_DIR", str(bootstrap_dir))
    monkeypatch.setenv("TXHY_DATA_DIR", str(data_dir))
    monkeypatch.delenv("TXHY_GPU_RUNTIME_DIR", raising=False)
    return bootstrap_dir, data_dir


def test_path_health_checks_disk_ascii_and_length(tmp_path: Path) -> None:
    ascii_dir = tmp_path / "gpu_rt"
    chinese_dir = tmp_path / "中文路径_gpu_runtime"

    class _LowDisk:
        total = 10 * 1024**3
        used = 9 * 1024**3
        free = 1 * 1024**3

    health_low = check_runtime_path_health(ascii_dir, disk_usage_fn=lambda _: _LowDisk())
    assert health_low.disk_space_ok is False
    assert any("剩余空间不足" in w for w in health_low.warnings)

    class _EnoughDisk:
        total = 100 * 1024**3
        used = 20 * 1024**3
        free = 80 * 1024**3

    health_cn = check_runtime_path_health(chinese_dir, disk_usage_fn=lambda _: _EnoughDisk())
    assert health_cn.disk_space_ok is True
    assert health_cn.has_non_ascii is True
    assert any("非 ASCII" in w for w in health_cn.warnings)


def test_patch_embeddable_pth_and_safe_zip_extract(tmp_path: Path) -> None:
    py_dir = tmp_path / "python"
    py_dir.mkdir()
    pth = py_dir / "python312._pth"
    pth.write_text("python312.zip\n.\n#import site\n", encoding="utf-8")

    patched = patch_embeddable_pth(py_dir)
    lines = patched.read_text(encoding="utf-8").splitlines()
    assert "import site" in lines
    assert "Lib\\site-packages" in lines
    assert (py_dir / "Lib" / "site-packages").is_dir()

    evil_zip = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil_zip, "w") as zf:
        zf.writestr("../escape.txt", "nope")
    with pytest.raises(ValueError, match="不安全"):
        _safe_extract_zip(evil_zip, tmp_path / "extract")

    good_zip = tmp_path / "good.zip"
    with zipfile.ZipFile(good_zip, "w") as zf:
        zf.writestr("hello.txt", "ok")
    _safe_extract_zip(good_zip, tmp_path / "extract_ok")
    assert (tmp_path / "extract_ok" / "hello.txt").read_text(encoding="utf-8") == "ok"


def test_installer_lifecycle_and_marker_guarded_uninstall(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    runtime_dir = tmp_path / "managed_gpu"
    installer = GpuRuntimeInstaller()

    def _fake_steps(target: Path, mirror: str, download_models: bool) -> dict:
        py_exe = get_gpu_python_exe(target)
        py_exe.parent.mkdir(parents=True, exist_ok=True)
        py_exe.write_bytes(b"fake-python")
        assert mirror == "cn"
        assert download_models is True
        return {
            "python_version": "3.12.10",
            "torch_version": "2.7.1+cu128",
            "cuda_version": "12.8",
            "cuda_available": True,
            "kernel_ok": True,
            "gpu_name": "NVIDIA GeForce RTX 5070 Laptop GPU",
            "compute_capability": [12, 0],
            "arch_list": ["sm_86", "sm_120"],
            "funasr_version": "1.2.6",
            "modelscope_version": "1.25.0",
        }

    st = installer.install(
        mirror="cn",
        download_models=True,
        target_dir=runtime_dir,
        steps_fn=_fake_steps,
    )
    assert st.installed is True
    assert st.cuda_available is True
    assert st.compute_capability == "12.0"
    assert st.gpu_name == "NVIDIA GeForce RTX 5070 Laptop GPU"
    assert st.warning_message == ""
    assert get_gpu_marker_path(runtime_dir).is_file()
    assert inspect_gpu_runtime().installed is True

    # Missing marker guard must refuse deletion
    foreign_dir = tmp_path / "foreign_dir"
    foreign_dir.mkdir()
    (foreign_dir / "keep.txt").write_text("safe", encoding="utf-8")
    with pytest.raises(ValueError, match=GPU_RUNTIME_MARKER_FILENAME):
        installer.uninstall(foreign_dir)
    assert (foreign_dir / "keep.txt").is_file()

    # Valid managed runtime uninstall removes directory and pointer
    res = installer.uninstall(runtime_dir)
    assert res["ok"] is True
    assert res["removed"] is True
    assert not runtime_dir.exists()
    assert inspect_gpu_runtime().installed is False


def test_installer_warns_when_rtx50_missing_sm120(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _isolate_env(tmp_path, monkeypatch)
    runtime_dir = tmp_path / "managed_gpu_old_torch"
    installer = GpuRuntimeInstaller()

    def _fake_steps(target: Path, mirror: str, download_models: bool) -> dict:
        py_exe = get_gpu_python_exe(target)
        py_exe.parent.mkdir(parents=True, exist_ok=True)
        py_exe.write_bytes(b"fake-python")
        return {
            "python_version": "3.12.10",
            "torch_version": "2.5.1+cu121",
            "cuda_version": "12.1",
            "cuda_available": True,
            "kernel_ok": True,
            "gpu_name": "NVIDIA GeForce RTX 5070 Laptop GPU",
            "compute_capability": [12, 0],
            "arch_list": ["sm_86", "sm_90"],
            "funasr_version": "1.2.6",
            "modelscope_version": "1.25.0",
        }

    st = installer.install(target_dir=runtime_dir, steps_fn=_fake_steps)
    assert "sm_120" in st.warning_message
    installer.uninstall(runtime_dir)


def test_gpu_runtime_api_frozen_guards_and_storage_conflict(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _, data_dir = _isolate_env(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)

    cfg = AppConfig(storage=StorageConfig(db_path=str(data_dir / "meetings.db")))
    container = AppContainer.create(config=cfg, config_path=data_dir / "config.yaml")
    app = create_app(container=container)

    with TestClient(app) as client:
        st_resp = client.get("/api/config/gpu/runtime/status")
        assert st_resp.status_code == 200
        assert st_resp.json()["installed"] is False
        assert st_resp.json()["cuda_supported"] is (sys.platform != "darwin")

        # PUT /api/config/asr rejects funasr when neither in-process nor managed runtime exists
        asr_bad = client.put("/api/config/asr", json={"provider": "funasr"})
        assert asr_bad.status_code == 400

        # Location update persists custom path
        custom_rt = tmp_path / "custom_gpu_rt"
        loc_resp = client.put("/api/config/gpu/runtime/location", json={"runtime_dir": str(custom_rt)})
        assert loc_resp.status_code == 200
        assert Path(loc_resp.json()["runtime_dir"]) == custom_rt.resolve()

        # Simulate active install -> storage migration must reject with 409 (when TXHY_DATA_DIR is unlocked)
        monkeypatch.delenv("TXHY_DATA_DIR", raising=False)
        container.gpu_runtime_installer.installing = True
        try:
            conflict = client.put(
                "/api/config/storage",
                json={"data_dir": str(tmp_path / "other_data"), "migrate_existing": False},
            )
            assert conflict.status_code == 409
            cancel_resp = client.post("/api/config/gpu/runtime/cancel")
            assert cancel_resp.status_code == 200
            assert cancel_resp.json()["cancelled"] is True
        finally:
            container.gpu_runtime_installer.installing = False
            monkeypatch.setenv("TXHY_DATA_DIR", str(data_dir))

        # Mocked install endpoint runs through managed runtime readiness in capabilities
        def _fake_install(**kwargs):
            target = Path(kwargs["target_dir"])
            target.mkdir(parents=True, exist_ok=True)
            get_gpu_marker_path(target).write_text("txhy-gpu-runtime\n", encoding="utf-8")
            py_exe = get_gpu_python_exe(target)
            py_exe.parent.mkdir(parents=True, exist_ok=True)
            py_exe.write_bytes(b"fake")
            get_gpu_manifest_path(target).write_text(
                json.dumps(
                    {
                        "status": "ready",
                        "cuda_available": True,
                        "kernel_ok": True,
                        "gpu_name": "NVIDIA RTX 5070 Laptop GPU",
                    }
                ),
                encoding="utf-8",
            )
            save_custom_gpu_runtime_dir(target)

        monkeypatch.setattr(container.gpu_runtime_installer, "install", _fake_install)
        install_resp = client.post(
            "/api/config/gpu/runtime/install",
            json={"mirror": "cn", "download_models": True, "runtime_dir": str(custom_rt)},
        )
        assert install_resp.status_code == 200
        assert install_resp.json()["started"] is True

        cfg_resp = client.get("/api/config")
        assert cfg_resp.status_code == 200
        caps = cfg_resp.json()["capabilities"]
        assert caps["gpu_runtime_mode"] == "managed_runtime"
        assert caps["gpu_runtime_installed"] is True
        assert caps["gpu_large_ready"] is True

        # Switch to gpu_large works using managed runtime
        mode_resp = client.put("/api/config/runtime-mode", json={"mode": "gpu_large"})
        assert mode_resp.status_code == 200
        assert mode_resp.json()["runtime_mode"] == "gpu_large"

        # Uninstall auto-switches back to light_cpu and deletes runtime dir
        del_resp = client.delete("/api/config/gpu/runtime")
        assert del_resp.status_code == 200
        assert del_resp.json()["removed"] is True
        assert del_resp.json()["switched_to_cpu"] is True
        assert container.config.runtime_mode == "light_cpu"
        assert not custom_rt.exists()

    # macOS guard check
    monkeypatch.setattr(sys, "platform", "darwin")
    with TestClient(app) as client:
        mac_install = client.post("/api/config/gpu/runtime/install", json={"mirror": "cn"})
        assert mac_install.status_code == 400
