"""End-to-end loopback tests for gpu_worker_script and gpu_worker_client."""

from __future__ import annotations

import os
from pathlib import Path
import sys
import numpy as np
import pytest

from src.adapters.gpu_worker_client import (
    GpuWorkerManager,
    RemoteCamPlusPlusEngine,
    RemoteFunASREngine,
)
from src.shared.config import ASRConfig, SpeakerConfig
from src.shared.gpu_worker_script import write_worker_script


def test_worker_script_end_to_end_ipc_with_stub_funasr(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Spawn real worker_server.py with a lightweight stub funasr package and verify full IPC."""
    runtime_dir = tmp_path / "rt"
    runtime_dir.mkdir()
    script_path = write_worker_script(runtime_dir)
    assert script_path.is_file()

    # Inject minimal stub funasr into a site-override dir so worker runs offline in milliseconds
    stub_pkg_dir = runtime_dir / "stub_site" / "funasr"
    stub_pkg_dir.mkdir(parents=True)
    (stub_pkg_dir / "__init__.py").write_text(
        """
import numpy as np

class AutoModel:
    def __init__(self, model, device="cpu", punc_model=None, disable_update=True):
        self.model = model
        self.device = device
        self.punc_model = punc_model

    def generate(self, input, disable_pbar=True, hotword=None):
        if "campplus" in self.model:
            return [{"spk_embedding": np.array([3.0, 4.0, 0.0], dtype=np.float32)}]
        hw = f"[{hotword}]" if hotword else ""
        return [{"text": f"测试识别{hw}:{int(len(input))}"}]
""",
        encoding="utf-8",
    )

    monkeypatch.setenv("PYTHONPATH", str(runtime_dir / "stub_site") + os.pathsep + os.environ.get("PYTHONPATH", ""))

    mgr = GpuWorkerManager(
        runtime_dir_getter=lambda: runtime_dir,
        python_exe_getter=lambda _: Path(sys.executable),
        startup_timeout=15.0,
        request_timeout=15.0,
    )
    try:
        asr_engine = RemoteFunASREngine(
            ASRConfig(provider="funasr", device="cpu", hotwords="热词甲"),
            mgr,
        )
        spk_engine = RemoteCamPlusPlusEngine(
            SpeakerConfig(backend="funasr", device="cpu"),
            mgr,
        )

        pcm = np.zeros(1600, dtype=np.float32)
        text = asr_engine.transcribe(pcm, 16000)
        assert text == "测试识别[热词甲]:1600"
        assert mgr.is_running is True

        emb = spk_engine.extract_embedding(pcm, 16000)
        assert emb is not None
        assert emb.shape == (3,)
        assert np.allclose(emb, np.array([0.6, 0.8, 0.0], dtype=np.float32), atol=1e-5)

        # Invalid sample rate rejected cleanly before HTTP call
        with pytest.raises(ValueError, match="16000Hz"):
            asr_engine.transcribe(pcm, 8000)
        with pytest.raises(ValueError, match="16000Hz"):
            spk_engine.extract_embedding(pcm, 8000)

        # Wrong token must receive 403
        base_url, _ = mgr.ensure_running()
        import httpx

        with httpx.Client(timeout=5.0) as client:
            denied = client.get(f"{base_url}/health", headers={"X-Worker-Token": "bad-token"})
            assert denied.status_code == 403
    finally:
        mgr.stop()
        assert mgr.is_running is False
