"""Subprocess client and protocol adapters for the external managed GPU FunASR worker."""

from __future__ import annotations

import base64
from collections import deque
import json
import logging
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any, Callable, Optional
import httpx
import numpy as np

from src.shared.config import ASRConfig, SpeakerConfig
from src.shared.gpu_runtime_paths import (
    get_gpu_modelscope_cache_dir,
    get_gpu_python_exe,
    get_gpu_runtime_dir,
)
from src.shared.gpu_worker_script import write_worker_script

logger = logging.getLogger(__name__)


def _creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def _encode_b64_header(value: str) -> str:
    if not value:
        return ""
    return base64.b64encode(value.encode("utf-8")).decode("ascii")


class GpuWorkerManager:
    """Manages lifecycle and loopback HTTP IPC for the external GPU worker process."""

    def __init__(
        self,
        runtime_dir_getter: Callable[[], Path] = get_gpu_runtime_dir,
        python_exe_getter: Optional[Callable[[Path], Path]] = None,
        startup_timeout: float = 25.0,
        request_timeout: float = 180.0,
    ) -> None:
        self._runtime_dir_getter = runtime_dir_getter
        self._python_exe_getter = python_exe_getter or get_gpu_python_exe
        self._startup_timeout = startup_timeout
        self._request_timeout = request_timeout
        self._lock = threading.Lock()
        self._proc: subprocess.Popen[str] | None = None
        self._port: int | None = None
        self._token: str = ""
        self._ready_file: Path | None = None
        self._log_tail: deque[str] = deque(maxlen=60)
        self._reader_thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None and self._port is not None

    def _base_url_locked(self) -> str:
        if self._port is None:
            raise RuntimeError("GPU 推理进程未启动。")
        return f"http://127.0.0.1:{self._port}"

    def _spawn_reader(self, proc: subprocess.Popen[str]) -> None:
        def _drain() -> None:
            if proc.stderr is None:
                return
            for line in proc.stderr:
                clean = line.strip()
                if clean:
                    with self._lock:
                        self._log_tail.append(clean)

        thread = threading.Thread(target=_drain, name="gpu-worker-stderr", daemon=True)
        thread.start()
        self._reader_thread = thread

    def _tail_text(self) -> str:
        with self._lock:
            return "\n".join(list(self._log_tail)[-12:])

    def ensure_running(self) -> tuple[str, str]:
        """Ensure the external GPU worker is running and return (base_url, token)."""
        with self._lock:
            if self._proc is not None and self._proc.poll() is None and self._port is not None:
                return self._base_url_locked(), self._token
            self._cleanup_locked()

            runtime_dir = self._runtime_dir_getter()
            py_exe = self._python_exe_getter(runtime_dir)
            if not py_exe.is_file():
                raise RuntimeError("未找到已安装的独立 GPU 运行环境，请先在「独显安装向导」中安装。")

            worker_script = write_worker_script(runtime_dir)
            cache_dir = get_gpu_modelscope_cache_dir(runtime_dir)
            cache_dir.mkdir(parents=True, exist_ok=True)
            token = secrets.token_hex(24)
            fd, ready_raw = tempfile.mkstemp(prefix="txhy_gpu_ready_", suffix=".json")
            os.close(fd)
            ready_file = Path(ready_raw)
            ready_file.unlink(missing_ok=True)

            env = {
                **os.environ,
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "PYTHONUNBUFFERED": "1",
                "MODELSCOPE_CACHE": str(cache_dir),
                "TXHY_GPU_WORKER_TOKEN": token,
            }
            self._log_tail.clear()
            proc = subprocess.Popen(
                [
                    str(py_exe),
                    str(worker_script),
                    "--host",
                    "127.0.0.1",
                    "--port",
                    "0",
                    "--ready-file",
                    str(ready_file),
                ],
                cwd=str(runtime_dir),
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=_creation_flags(),
            )
            self._proc = proc
            self._token = token
            self._ready_file = ready_file
            self._spawn_reader(proc)

        deadline = time.monotonic() + self._startup_timeout
        port: int | None = None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                detail = self._tail_text()
                self.stop()
                raise RuntimeError(f"独显推理进程启动失败（退出码 {proc.returncode}）：{detail}")
            if ready_file.is_file():
                try:
                    info = json.loads(ready_file.read_text(encoding="utf-8"))
                    port = int(info["port"])
                    break
                except Exception:
                    pass
            time.sleep(0.05)

        if port is None:
            detail = self._tail_text()
            self.stop()
            raise RuntimeError(f"独显推理进程启动超时（{self._startup_timeout:.0f}s）：{detail}")

        base_url = f"http://127.0.0.1:{port}"
        try:
            with httpx.Client(timeout=5.0) as client:
                resp = client.get(f"{base_url}/health", headers={"X-Worker-Token": token})
                resp.raise_for_status()
        except Exception as exc:
            detail = self._tail_text()
            self.stop()
            raise RuntimeError(f"独显推理进程健康检查失败：{exc} {detail}".strip()) from exc

        with self._lock:
            self._port = port
        logger.info("Managed GPU worker ready at %s (pid=%s)", base_url, proc.pid)
        return base_url, token

    def post_pcm(
        self,
        endpoint: str,
        samples: np.ndarray,
        headers: dict[str, str],
    ) -> dict[str, Any]:
        """Send float32 mono PCM bytes to the running GPU worker and parse JSON response."""
        base_url, token = self.ensure_running()
        payload = np.ascontiguousarray(samples, dtype="<f4").reshape(-1).tobytes()
        req_headers = {
            "Content-Type": "application/octet-stream",
            "X-Worker-Token": token,
            **headers,
        }
        try:
            with httpx.Client(timeout=self._request_timeout) as client:
                resp = client.post(f"{base_url}{endpoint}", content=payload, headers=req_headers)
                if resp.status_code >= 400:
                    try:
                        err = resp.json().get("error", resp.text)
                    except Exception:
                        err = resp.text
                    raise RuntimeError(f"独显推理请求失败 ({resp.status_code})：{err}")
                return resp.json()
        except httpx.RequestError as exc:
            detail = self._tail_text()
            self.stop()
            raise RuntimeError(f"独显推理进程通信中断：{exc} {detail}".strip()) from exc

    def _cleanup_locked(self) -> None:
        if self._ready_file is not None:
            self._ready_file.unlink(missing_ok=True)
            self._ready_file = None
        self._proc = None
        self._port = None
        self._token = ""

    def stop(self) -> None:
        """Gracefully shut down the external GPU worker and free VRAM."""
        with self._lock:
            proc = self._proc
            port = self._port
            token = self._token
            ready_file = self._ready_file
            self._proc = None
            self._port = None
            self._token = ""
            self._ready_file = None

        if port is not None and token:
            try:
                with httpx.Client(timeout=1.5) as client:
                    client.post(
                        f"http://127.0.0.1:{port}/shutdown",
                        headers={"X-Worker-Token": token},
                    )
            except Exception:
                pass

        if proc is not None and proc.poll() is None:
            try:
                proc.wait(timeout=3.0)
            except Exception:
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass

        if ready_file is not None:
            ready_file.unlink(missing_ok=True)


class RemoteFunASREngine:
    """ASREngine adapter delegating transcription to the managed external GPU worker."""

    def __init__(self, config: ASRConfig, worker_manager: GpuWorkerManager) -> None:
        self._config = config
        self._worker = worker_manager

    def transcribe(self, samples: np.ndarray, sample_rate: int) -> str:
        if samples.size == 0:
            return ""
        if sample_rate != 16000:
            raise ValueError(f"FunASREngine requires 16000Hz audio, got {sample_rate}Hz")
        data = self._worker.post_pcm(
            "/transcribe",
            samples,
            headers={
                "X-Sample-Rate": str(sample_rate),
                "X-Device": self._config.device or "cuda:0",
                "X-Asr-Model-B64": _encode_b64_header(self._config.funasr_model),
                "X-Punc-Model-B64": _encode_b64_header(self._config.funasr_punc_model),
                "X-Hotwords-B64": _encode_b64_header(self._config.hotwords.strip()),
            },
        )
        return str(data.get("text") or "").strip()


class RemoteCamPlusPlusEngine:
    """SpeakerEmbeddingEngine adapter delegating CAM++ embeddings to the GPU worker."""

    def __init__(self, config: SpeakerConfig, worker_manager: GpuWorkerManager) -> None:
        self._config = config
        self._worker = worker_manager

    def extract_embedding(self, samples: np.ndarray, sample_rate: int) -> Optional[np.ndarray]:
        if samples.size == 0:
            return None
        if sample_rate != 16000:
            raise ValueError(f"CAM++ requires 16000Hz audio, got {sample_rate}Hz")
        data = self._worker.post_pcm(
            "/embed",
            samples,
            headers={
                "X-Sample-Rate": str(sample_rate),
                "X-Device": self._config.device or "cuda:0",
                "X-Speaker-Model-B64": _encode_b64_header(self._config.campp_model),
            },
        )
        raw_emb = data.get("embedding")
        if not raw_emb:
            return None
        vec = np.asarray(raw_emb, dtype=np.float32).reshape(-1)
        norm = float(np.linalg.norm(vec))
        if norm <= 1e-12:
            return None
        return (vec / norm).astype(np.float32)
