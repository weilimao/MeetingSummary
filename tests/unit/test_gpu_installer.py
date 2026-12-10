"""Targeted unit, batch-script, and API tests for GPU setup & model pre-cache."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path
from fastapi.testclient import TestClient
import pytest

from src.api.container import AppContainer
from src.api.server import create_app
from src.shared.config import AppConfig, StorageConfig
from src.shared.gpu_installer import (
    GpuModelDownloadManager,
    build_gpu_install_commands,
    build_gpu_install_script,
    inspect_gpu_models,
    probe_nvidia_hardware,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
INSTALL_GPU_BAT = PROJECT_ROOT / "install_gpu.bat"
UTF8_BOM = b"\xef\xbb\xbf"
CRLF = b"\r\n"


@pytest.fixture
def sandbox_dir() -> Iterator[Path]:
    temp_path = Path(tempfile.mkdtemp(prefix="txhy_gpu_bat_test_"))
    try:
        yield temp_path
    finally:
        shutil.rmtree(temp_path, ignore_errors=True)


def test_install_gpu_bat_encoding_and_missing_env_branch(sandbox_dir: Path) -> None:
    """Verify root install_gpu.bat uses UTF-8 without BOM, CRLF, and fails gracefully on missing env."""
    assert INSTALL_GPU_BAT.is_file(), f"Missing {INSTALL_GPU_BAT}"
    raw = INSTALL_GPU_BAT.read_bytes()
    assert not raw.startswith(UTF8_BOM)
    assert CRLF in raw
    for idx, byte in enumerate(raw):
        if byte == 0x0A:
            assert idx > 0 and raw[idx - 1] == 0x0D

    text = raw.decode("utf-8")
    assert "chcp 65001 >nul" in text
    assert "https://download.pytorch.org/whl/cu128" in text

    missing_python = sandbox_dir / "missing_env" / "python.exe"
    patched = text.replace(
        r'set "PYTHON=%USERPROFILE%\.conda\envs\txhy-summary\python.exe"',
        f'set "PYTHON={missing_python}"',
    )
    test_bat = sandbox_dir / "install_gpu_missing.bat"
    test_bat.write_bytes(patched.encode("utf-8"))

    env_vars = {"TXHY_NO_PAUSE": "1"}
    proc = subprocess.run(
        ["cmd.exe", "/c", str(test_bat)],
        cwd=str(sandbox_dir),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**__import__("os").environ, **env_vars},
        timeout=20,
        check=False,
    )
    assert proc.returncode == 1
    assert "[ERROR] 未找到独立环境 txhy-summary" in proc.stdout


def test_build_gpu_install_script_mirrors_and_sanitization() -> None:
    """Verify mirror switches and injection-safe path sanitization in generated scripts."""
    cn_cmds = build_gpu_install_commands("cn")
    off_cmds = build_gpu_install_commands("official")
    assert any("pypi.tuna.tsinghua.edu.cn" in c for c in cn_cmds)
    assert all("tsinghua" not in c for c in off_cmds)

    script = build_gpu_install_script(
        python_exe='C:\\Env\\python.exe" & calc.exe',
        project_root="E:\\GPT\\Proj\r\n& whoami",
        mirror="cn",
        download_models=True,
    )
    assert "\r\n" in script
    assert "calc.exe" in script
    assert '" & calc.exe' not in script
    assert "\n& whoami" not in script
    assert "src.shared.gpu_installer --precache" in script


def test_probe_nvidia_hardware_and_inspect_gpu_models(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Verify hardware probe fallback and ModelScope directory cache inspection."""
    class _FakeProc:
        returncode = 0
        stdout = "NVIDIA GeForce RTX 5070 Laptop GPU\n"

    monkeypatch.setattr("src.shared.gpu_installer.subprocess.run", lambda *a, **kw: _FakeProc())
    ok, name = probe_nvidia_hardware()
    assert ok is True
    assert name == "NVIDIA GeForce RTX 5070 Laptop GPU"

    def _raise_err(*args, **kwargs):
        raise OSError("blocked")

    monkeypatch.setattr("src.shared.gpu_installer.subprocess.run", _raise_err)
    ok2, name2 = probe_nvidia_hardware()
    assert ok2 is False
    assert name2 is None

    cache_root = tmp_path / "ms_cache"
    empty_status = inspect_gpu_models(cache_dir=cache_root)
    assert empty_status.all_ready is False
    assert empty_status.asr_ready is False

    # Populate mock ModelScope folders
    asr_dir = cache_root / "hub" / "iic" / "speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-pytorch"
    punc_dir = cache_root / "hub" / "iic" / "punc_ct-transformer_zh-cn-common-vocab272727-pytorch"
    spk_dir = cache_root / "hub" / "iic" / "speech_campplus_sv_zh-cn_16k-common"
    for d in (asr_dir, punc_dir, spk_dir):
        d.mkdir(parents=True, exist_ok=True)
        (d / "model.pt").write_bytes(b"weights")

    ready_status = inspect_gpu_models(cache_dir=cache_root)
    assert ready_status.asr_ready is True
    assert ready_status.punc_ready is True
    assert ready_status.speaker_ready is True
    assert ready_status.all_ready is True


def test_gpu_model_download_manager_and_api_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify GpuModelDownloadManager lifecycle and /api/config/gpu/* endpoints."""
    cache_root = tmp_path / "ms_cache"
    mgr = GpuModelDownloadManager()
    called_models: list[str] = []

    def _fake_loader(asr_m: str, punc_m: str, spk_m: str, stage_cb) -> None:
        stage_cb("正在后台下载语音识别与标点大模型 (paraformer-zh + ct-punc)...")
        model_dir = cache_root / "hub" / "iic" / "paraformer-zh"
        model_dir.mkdir(parents=True, exist_ok=True)
        (model_dir / "model.pt").write_bytes(b"weights" * 64)
        stage_cb("正在后台下载独显声纹大模型 (CAM++)...")
        called_models.extend([asr_m, punc_m, spk_m])

    status = mgr.download_models(
        asr_model="paraformer-zh",
        punc_model="ct-punc",
        speaker_model="iic/speech_campplus_sv_zh-cn_16k-common",
        cache_dir=cache_root,
        loader_fn=_fake_loader,
    )
    assert called_models == ["paraformer-zh", "ct-punc", "iic/speech_campplus_sv_zh-cn_16k-common"]
    assert status.all_ready is True
    assert mgr.downloading is False
    assert (cache_root / "txhy_gpu_models_ready.json").is_file()
    gpu_prog = mgr.get_progress()
    assert gpu_prog["phase"] == "completed"
    assert gpu_prog["completed_items"] == 2
    assert gpu_prog["downloaded_bytes"] >= len(b"weights" * 64)

    # API test with isolated AppContainer
    monkeypatch.setenv("MODELSCOPE_CACHE", str(tmp_path / "empty_ms_cache"))
    cfg = AppConfig(storage=StorageConfig(db_path=str(tmp_path / "gpu_test.db")))
    container = AppContainer.create(config=cfg, config_path=tmp_path / "config.yaml")
    app = create_app(container=container)

    with TestClient(app) as client:
        cfg_resp = client.get("/api/config")
        assert cfg_resp.status_code == 200
        cfg_json = cfg_resp.json()
        assert "gpu_models" in cfg_json
        assert "gpu_setup" in cfg_json
        assert cfg_json["gpu_models"]["all_ready"] is False

        script_resp = client.get("/api/config/gpu/install-script?mirror=cn")
        assert script_resp.status_code == 200
        assert "install_gpu.bat" in script_resp.headers.get("content-disposition", "")
        assert "https://pypi.tuna.tsinghua.edu.cn/simple" in script_resp.text

        # Missing funasr -> /gpu/models/download rejects cleanly with 400
        monkeypatch.setattr(
            "src.api.routes_config._probe_capabilities",
            lambda: {
                "sherpa_onnx_installed": True,
                "funasr_installed": False,
                "modelscope_installed": False,
                "torch_installed": False,
                "cuda_available": False,
                "gpu_name": None,
                "nvidia_gpu_detected": True,
                "hardware_gpu_name": "NVIDIA RTX 4070",
                "gpu_large_ready": False,
            },
        )
        blocked_dl = client.post("/api/config/gpu/models/download")
        assert blocked_dl.status_code == 400

        # Present funasr -> triggers background download task using mocked downloader
        monkeypatch.setattr(
            "src.api.routes_config._probe_capabilities",
            lambda: {
                "sherpa_onnx_installed": True,
                "funasr_installed": True,
                "modelscope_installed": True,
                "torch_installed": True,
                "cuda_available": True,
                "gpu_name": "NVIDIA RTX 4070",
                "nvidia_gpu_detected": True,
                "hardware_gpu_name": "NVIDIA RTX 4070",
                "gpu_large_ready": True,
            },
        )
        monkeypatch.setattr(
            container.gpu_model_downloader,
            "download_models",
            lambda *a, **kw: None,
        )
        ok_dl = client.post("/api/config/gpu/models/download")
        assert ok_dl.status_code == 200
        assert ok_dl.json()["started"] is True

        st_resp = client.get("/api/config/gpu/models/status")
        assert st_resp.status_code == 200
        assert "cache_dir" in st_resp.json()
        assert "progress" in st_resp.json()
