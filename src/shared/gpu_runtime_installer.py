"""Managed external GPU Python runtime lifecycle manager and manifest inspector."""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import threading
from typing import Any, Callable, Literal, Optional

from src.shared.download_progress import DownloadProgressTracker
from src.shared.gpu_runtime_bootstrap import (
    PYPI_SIMPLE_URLS_CN,
    PYPI_SIMPLE_URLS_OFFICIAL,
    PYTHON_EMBED_URLS_CN,
    PYTHON_EMBED_URLS_OFFICIAL,
    PYTHON_EMBED_VERSION,
    SMOKE_CHECK_CODE,
    TORCH_CU128_URLS_CN,
    TORCH_CU128_URLS_OFFICIAL,
    build_compatibility_warning,
    compute_dir_size_bytes,
    creation_flags,
    patch_embeddable_pth,
    resolve_pip_wheel_url,
    run_managed_precache,
    safe_extract_zip as _safe_extract_zip,
    stream_download_with_mirrors,
)
from src.shared.gpu_runtime_paths import (
    GPU_RUNTIME_MARKER_FILENAME,
    MIN_REQUIRED_FREE_BYTES,
    check_runtime_path_health,
    get_default_gpu_runtime_dir,
    get_gpu_manifest_path,
    get_gpu_marker_path,
    get_gpu_modelscope_cache_dir,
    get_gpu_python_dir,
    get_gpu_python_exe,
    get_gpu_runtime_dir,
    get_gpu_worker_script_path,
    save_custom_gpu_runtime_dir,
)
from src.shared.gpu_worker_script import WORKER_SCRIPT_VERSION, write_worker_script

logger = logging.getLogger(__name__)

__all__ = [
    "GpuRuntimeInstaller",
    "GpuRuntimeStatus",
    "_safe_extract_zip",
    "inspect_gpu_runtime",
    "patch_embeddable_pth",
    "resolve_active_gpu_cache_dir",
    "run_managed_precache",
]


@dataclass(slots=True)
class GpuRuntimeStatus:
    """Status snapshot describing the external managed GPU Python runtime."""

    installed: bool
    runtime_dir: str
    default_runtime_dir: str
    is_custom_dir: bool
    python_exe: str
    modelscope_cache_dir: str
    torch_installed: bool = False
    funasr_installed: bool = False
    modelscope_installed: bool = False
    cuda_available: bool = False
    kernel_ok: bool = False
    gpu_name: str | None = None
    torch_version: str = ""
    cuda_version: str = ""
    compute_capability: str = ""
    python_version: str = ""
    worker_version: str = ""
    mirror: str = ""
    installed_at: str = ""
    warning_message: str = ""
    installing: bool = False
    last_error: str | None = None
    stage_message: str = ""
    free_bytes: int | None = None
    min_required_bytes: int = MIN_REQUIRED_FREE_BYTES
    path_warnings: list[str] | None = None


def resolve_active_gpu_cache_dir() -> Path | None:
    """Return managed ModelScope cache directory unless MODELSCOPE_CACHE overrides it."""
    if os.environ.get("MODELSCOPE_CACHE", "").strip():
        return None
    if sys.platform != "darwin" and inspect_gpu_runtime().installed:
        return get_gpu_modelscope_cache_dir()
    return None


def inspect_gpu_runtime(runtime_dir: Optional[str | Path] = None) -> GpuRuntimeStatus:
    """Inspect managed GPU runtime manifest without spawning Python on every poll."""
    resolved = get_gpu_runtime_dir(runtime_dir)
    default_dir = get_default_gpu_runtime_dir().resolve()
    py_exe = get_gpu_python_exe(resolved)
    cache_dir = get_gpu_modelscope_cache_dir(resolved)
    manifest_path = get_gpu_manifest_path(resolved)
    path_health = check_runtime_path_health(resolved)

    status = GpuRuntimeStatus(
        installed=False,
        runtime_dir=str(resolved),
        default_runtime_dir=str(default_dir),
        is_custom_dir=resolved != default_dir,
        python_exe=str(py_exe),
        modelscope_cache_dir=str(cache_dir),
        free_bytes=path_health.free_bytes,
        min_required_bytes=path_health.min_required_bytes,
        path_warnings=path_health.warnings,
    )
    if not py_exe.is_file() or not manifest_path.is_file():
        return status
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:
        return status
    if not isinstance(manifest, dict) or manifest.get("status") != "ready":
        return status

    cc_val = manifest.get("compute_capability")
    cc_text = f"{cc_val[0]}.{cc_val[1]}" if isinstance(cc_val, list) and len(cc_val) == 2 else str(cc_val or "")
    status.installed = status.torch_installed = status.funasr_installed = status.modelscope_installed = True
    status.cuda_available = bool(manifest.get("cuda_available"))
    status.kernel_ok = bool(manifest.get("kernel_ok", status.cuda_available))
    status.gpu_name = manifest.get("gpu_name") or None
    status.torch_version = str(manifest.get("torch_version") or "")
    status.cuda_version = str(manifest.get("cuda_version") or "")
    status.compute_capability = cc_text
    status.python_version = str(manifest.get("python_version") or "")
    status.worker_version = str(manifest.get("worker_version") or "")
    status.mirror = str(manifest.get("mirror") or "")
    status.installed_at = str(manifest.get("installed_at") or "")
    status.warning_message = str(manifest.get("warning_message") or "")
    return status


class GpuRuntimeInstaller:
    """Coordinates background installation, cancellation, diagnostics, and safe removal."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.installing = False
        self.last_error: str | None = None
        self.stage_message: str = ""
        self.progress_tracker = DownloadProgressTracker()
        self._logs: deque[str] = deque(maxlen=120)
        self._cancel_event = threading.Event()
        self._active_proc: subprocess.Popen[str] | None = None

    def get_progress(self) -> dict[str, Any]:
        return self.progress_tracker.snapshot()

    def get_log_tail(self) -> list[str]:
        with self._lock:
            return list(self._logs)

    def _append_log(self, line: str) -> None:
        clean = line.strip()
        if clean:
            with self._lock:
                self._logs.append(clean)

    def _set_stage(self, message: str) -> None:
        with self._lock:
            self.stage_message = message
        self.progress_tracker.set_stage_message(message)
        self._append_log(message)

    def cancel(self) -> bool:
        """Request cancellation of the active installation and terminate its subprocess."""
        with self._lock:
            if not self.installing:
                return False
            self._cancel_event.set()
            proc = self._active_proc
        self._append_log("[INFO] 正在取消安装并清理子进程...")
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=2.0)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        return True

    def _check_cancelled(self) -> None:
        if self._cancel_event.is_set():
            raise RuntimeError("安装已取消，可随时重新安装。")

    def _build_env(self, cache_dir: Path, extra_pythonpath: str = "") -> dict[str, str]:
        env = {
            **os.environ,
            "PYTHONUTF8": "1",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONUNBUFFERED": "1",
            "PIP_DISABLE_PIP_VERSION_CHECK": "1",
            "MODELSCOPE_CACHE": str(cache_dir),
        }
        if extra_pythonpath:
            env["PYTHONPATH"] = extra_pythonpath
        else:
            env.pop("PYTHONPATH", None)
        return env

    def _run_subprocess_monitored(
        self,
        cmd: list[str],
        *,
        cwd: Path,
        env: dict[str, str],
        monitor_dir: Path,
        stage_prefix: str,
    ) -> tuple[int, str]:
        self._check_cancelled()
        baseline_bytes = compute_dir_size_bytes(monitor_dir)
        stop_monitor = threading.Event()

        def _monitor() -> None:
            while not stop_monitor.wait(0.6):
                delta = max(0, compute_dir_size_bytes(monitor_dir) - baseline_bytes)
                self.progress_tracker.set_absolute_bytes(delta)

        mon_thread = threading.Thread(target=_monitor, name="gpu-rt-dir-monitor", daemon=True)
        mon_thread.start()
        proc = subprocess.Popen(
            cmd,
            cwd=str(cwd),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=creation_flags(),
        )
        with self._lock:
            self._active_proc = proc

        captured: deque[str] = deque(maxlen=60)
        try:
            assert proc.stdout is not None
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                captured.append(line)
                self._append_log(line)
                if line.startswith("[STAGE] "):
                    self._set_stage(line[len("[STAGE] ") :])
                elif line.startswith("Downloading "):
                    pkg = line.split()[1] if len(line.split()) > 1 else ""
                    self.progress_tracker.set_stage_message(f"{stage_prefix}：正在下载 {pkg}")
                elif line.startswith("Installing collected packages"):
                    self.progress_tracker.set_stage_message(f"{stage_prefix}：正在安装依赖包...")
            rc = proc.wait()
            self._check_cancelled()
            return rc, "\n".join(captured)
        finally:
            stop_monitor.set()
            mon_thread.join(timeout=1.5)
            with self._lock:
                self._active_proc = None

    def _run_pip_mirrors(
        self,
        *,
        item_label: str,
        urls: tuple[str, ...],
        build_args: Callable[[str], list[str]],
        runtime_dir: Path,
        cache_dir: Path,
        stage_prefix: str,
    ) -> None:
        last_err = ""
        for idx, index_url in enumerate(urls):
            self._check_cancelled()
            label = f"正在安装 {item_label}（源 {idx + 1}/{len(urls)}）"
            self.progress_tracker.begin_item(item_label, stage_message=label)
            self._append_log(f"[STEP] {label}: {index_url}")
            rc, out = self._run_subprocess_monitored(
                build_args(index_url),
                cwd=runtime_dir,
                env=self._build_env(cache_dir),
                monitor_dir=runtime_dir,
                stage_prefix=stage_prefix,
            )
            if rc == 0:
                self.progress_tracker.complete_item(f"{item_label} 安装完成。")
                return
            last_err = out.splitlines()[-1] if out else f"exit={rc}"
            self._append_log(f"[WARN] 源 {index_url} 安装失败，尝试备用源: {last_err}")
        raise RuntimeError(f"{item_label} 安装失败：{last_err}")

    def _bootstrap_pip(
        self, py_exe: Path, runtime_dir: Path, cache_dir: Path, tmp_dir: Path, mirror: Literal["cn", "official"]
    ) -> None:
        urls = PYPI_SIMPLE_URLS_CN if mirror == "cn" else PYPI_SIMPLE_URLS_OFFICIAL
        last_exc: Exception | None = None
        for index_url in urls:
            self._check_cancelled()
            try:
                self._set_stage(f"正在准备 pip 包管理工具（{index_url}）...")
                whl_url = resolve_pip_wheel_url(index_url)
                pip_whl = tmp_dir / "pip_bootstrap.whl"
                stream_download_with_mirrors(
                    (whl_url,), pip_whl, self.progress_tracker, "正在下载 pip 安装工具", timeout=120.0
                )
                rc, out = self._run_subprocess_monitored(
                    [str(py_exe), "-m", "pip", "install", "--no-warn-script-location", "--upgrade", "pip", "setuptools", "wheel", "-i", index_url],
                    cwd=runtime_dir,
                    env=self._build_env(cache_dir, extra_pythonpath=str(pip_whl)),
                    monitor_dir=runtime_dir,
                    stage_prefix="初始化 pip",
                )
                if rc == 0:
                    return
                last_exc = RuntimeError(out.splitlines()[-1] if out else f"exit={rc}")
            except Exception as exc:
                last_exc = exc
                self._append_log(f"[WARN] 引导 pip 源 {index_url} 失败: {exc}")
        raise RuntimeError(f"初始化 pip 失败：{last_exc}")

    def _execute_default_steps(
        self, resolved: Path, mirror: Literal["cn", "official"], download_models: bool,
        asr_model: str, punc_model: str, speaker_model: str,
    ) -> dict[str, Any]:
        if sys.platform == "darwin":
            raise RuntimeError("macOS 平台不支持 NVIDIA CUDA 独显运行模块。")
        py_dir, py_exe = get_gpu_python_dir(resolved), get_gpu_python_exe(resolved)
        cache_dir, tmp_dir = get_gpu_modelscope_cache_dir(resolved), resolved / "_tmp"
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp_dir.mkdir(parents=True, exist_ok=True)
        try:
            self.progress_tracker.begin_item("Python 3.12 运行环境", stage_message="正在下载独立 Python 3.12 环境...")
            if not py_exe.is_file():
                py_urls = PYTHON_EMBED_URLS_CN if mirror == "cn" else PYTHON_EMBED_URLS_OFFICIAL
                py_zip = tmp_dir / f"python-{PYTHON_EMBED_VERSION}-embed-amd64.zip"
                stream_download_with_mirrors(py_urls, py_zip, self.progress_tracker, "正在下载独立 Python 3.12 环境", timeout=180.0)
                self._check_cancelled()
                self.progress_tracker.set_phase("extracting", stage_message="正在解压独立 Python 3.12 环境...", percent=100.0)
                _safe_extract_zip(py_zip, py_dir)
                patch_embeddable_pth(py_dir)
                py_zip.unlink(missing_ok=True)
            else:
                patch_embeddable_pth(py_dir)
            self._bootstrap_pip(py_exe, resolved, cache_dir, tmp_dir, mirror)
            self.progress_tracker.complete_item("独立 Python 3.12 环境就绪。")

            self._run_pip_mirrors(
                item_label="PyTorch CUDA 12.8",
                urls=TORCH_CU128_URLS_CN if mirror == "cn" else TORCH_CU128_URLS_OFFICIAL,
                build_args=lambda u: [str(py_exe), "-m", "pip", "install", "--no-warn-script-location", "--upgrade", "torch", "torchaudio", "--index-url", u],
                runtime_dir=resolved, cache_dir=cache_dir, stage_prefix="PyTorch CUDA 12.8",
            )
            self._run_pip_mirrors(
                item_label="FunASR + ModelScope",
                urls=PYPI_SIMPLE_URLS_CN if mirror == "cn" else PYPI_SIMPLE_URLS_OFFICIAL,
                build_args=lambda u: [str(py_exe), "-m", "pip", "install", "--no-warn-script-location", "--upgrade", "funasr", "modelscope", "numpy>=1.26.4,<2.3.0", "-i", u],
                runtime_dir=resolved, cache_dir=cache_dir, stage_prefix="FunASR + ModelScope",
            )

            self.progress_tracker.begin_item("CUDA 环境验证", stage_message="正在写入推理组件并校验显卡 CUDA...")
            worker_script = write_worker_script(resolved)
            rc, out = self._run_subprocess_monitored(
                [str(py_exe), "-c", SMOKE_CHECK_CODE],
                cwd=resolved, env=self._build_env(cache_dir), monitor_dir=resolved, stage_prefix="验证 CUDA 环境",
            )
            if rc != 0:
                raise RuntimeError(f"独显环境导入校验失败：{out.splitlines()[-1] if out else f'exit={rc}'}")
            probe = next((json.loads(line[len("TXHY_PROBE="):]) for line in reversed(out.splitlines()) if line.startswith("TXHY_PROBE=")), None)
            if probe is None:
                raise RuntimeError("独显环境校验未返回有效状态。")
            self.progress_tracker.complete_item("独显运行环境校验通过。")

            if download_models:
                self.progress_tracker.begin_item("独显大模型权重", stage_message="正在下载独显大模型权重 (Paraformer-zh + ct-punc + CAM++)...")
                rc_m, out_m = self._run_subprocess_monitored(
                    [str(py_exe), str(worker_script), "--precache", "--asr-model", asr_model, "--punc-model", punc_model, "--speaker-model", speaker_model],
                    cwd=resolved, env=self._build_env(cache_dir), monitor_dir=cache_dir, stage_prefix="独显大模型权重",
                )
                if rc_m != 0:
                    self._append_log(f"[WARN] 模型预下载未完全成功: {out_m.splitlines()[-1] if out_m else f'exit={rc_m}'}")
                self.progress_tracker.complete_item("独显大模型权重处理完成。")
            return probe
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    def install(
        self, *, mirror: Literal["cn", "official"] = "cn", download_models: bool = True,
        asr_model: str = "paraformer-zh", punc_model: str = "ct-punc",
        speaker_model: str = "iic/speech_campplus_sv_zh-cn_16k-common",
        target_dir: Optional[str | Path] = None,
        steps_fn: Callable[[Path, Literal["cn", "official"], bool], dict[str, Any]] | None = None,
    ) -> GpuRuntimeStatus:
        """Install the managed external GPU runtime synchronously (for BackgroundTasks)."""
        with self._lock:
            if self.installing:
                raise RuntimeError("独显运行模块正在安装中，请勿重复启动。")
            self.installing = True
            self.last_error = None
            self._cancel_event.clear()
            self._logs.clear()

        resolved = get_gpu_runtime_dir(target_dir)
        self.progress_tracker.start(5 if download_models else 4, "正在检查目标磁盘与路径...")
        self._append_log(f"[INFO] 安装目录: {resolved} | 源模式: {mirror}")
        try:
            health = check_runtime_path_health(resolved)
            for warn in health.warnings:
                self._append_log(f"[WARN] {warn}")
            if not health.disk_space_ok:
                raise RuntimeError(health.warnings[0])
            resolved.mkdir(parents=True, exist_ok=True)
            get_gpu_marker_path(resolved).write_text("txhy-gpu-runtime\n", encoding="utf-8")
            save_custom_gpu_runtime_dir(resolved)
            probe = (
                steps_fn(resolved, mirror, download_models)
                if steps_fn is not None
                else self._execute_default_steps(resolved, mirror, download_models, asr_model, punc_model, speaker_model)
            )
            warning_msg = build_compatibility_warning(probe)
            manifest = {
                "status": "ready", "worker_version": WORKER_SCRIPT_VERSION,
                "python_version": probe.get("python_version", ""), "torch_version": probe.get("torch_version", ""),
                "cuda_version": probe.get("cuda_version", ""), "cuda_available": bool(probe.get("cuda_available")),
                "kernel_ok": bool(probe.get("kernel_ok", probe.get("cuda_available"))),
                "gpu_name": probe.get("gpu_name"), "compute_capability": probe.get("compute_capability"),
                "funasr_version": probe.get("funasr_version", ""), "modelscope_version": probe.get("modelscope_version", ""),
                "mirror": mirror, "warning_message": warning_msg, "installed_at": datetime.now(timezone.utc).isoformat(),
            }
            manifest_path = get_gpu_manifest_path(resolved)
            tmp_manifest = manifest_path.with_suffix(".json.tmp")
            tmp_manifest.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp_manifest.replace(manifest_path)
            done_msg = warning_msg or "独显大模型运行模块已安装完成，点击「立即启用独显模式」即可使用！"
            with self._lock:
                self.stage_message = done_msg
            self.progress_tracker.finish(done_msg)
            return inspect_gpu_runtime(resolved)
        except Exception as exc:
            err_msg = str(exc)
            self.last_error = err_msg
            with self._lock:
                self.stage_message = ""
            self.progress_tracker.fail(err_msg)
            self._append_log(f"[ERROR] {err_msg}")
            logger.warning("Managed GPU runtime install failed: %s", err_msg)
            raise
        finally:
            with self._lock:
                self.installing = False
                self._active_proc = None

    def uninstall(self, runtime_dir: Optional[str | Path] = None) -> dict[str, Any]:
        """Safely remove managed GPU runtime only when marker file confirms ownership."""
        with self._lock:
            if self.installing:
                raise RuntimeError("请先取消或等待当前安装结束，再卸载独显模块。")
        resolved = get_gpu_runtime_dir(runtime_dir)
        removed = False
        if resolved.exists():
            if not get_gpu_marker_path(resolved).is_file():
                raise ValueError(
                    f"目录 {resolved} 缺少受管标记文件 {GPU_RUNTIME_MARKER_FILENAME}，已拒绝删除以防误删其他文件。"
                )
            shutil.rmtree(resolved)
            removed = True
        save_custom_gpu_runtime_dir(None)
        self.last_error = None
        self.stage_message = ""
        self.progress_tracker = DownloadProgressTracker()
        with self._lock:
            self._logs.clear()
        return {"ok": True, "removed": removed, "runtime_dir": str(resolved)}

    def status_payload(self, runtime_dir: Optional[str | Path] = None) -> dict[str, Any]:
        """Return API-ready status payload merging inspection, live progress, and log tail."""
        return {
            **asdict(inspect_gpu_runtime(runtime_dir)),
            "installing": self.installing,
            "last_error": self.last_error,
            "stage_message": self.stage_message,
            "progress": self.get_progress(),
            "log_tail": self.get_log_tail(),
        }
