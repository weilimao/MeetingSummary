"""GPU dependency inspection, installer script generator, and FunASR model pre-cache manager."""

from __future__ import annotations

import argparse
from dataclasses import dataclass
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import threading
from typing import Any, Callable, Literal

from src.shared.download_progress import DownloadProgressTracker

logger = logging.getLogger(__name__)

PYTORCH_CU128_INDEX_URL = "https://download.pytorch.org/whl/cu128"
CN_PYPI_MIRROR_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"

GPU_ASR_MODEL_KEYWORDS = (
    "paraformer-zh",
    "speech_paraformer-large_asr_nat-zh-cn-16k-common-vocab8404-pytorch",
)
GPU_PUNC_MODEL_KEYWORDS = (
    "ct-punc",
    "punc_ct-transformer_zh-cn-common-vocab272727-pytorch",
)
GPU_SPEAKER_MODEL_KEYWORDS = (
    "speech_campplus_sv_zh-cn_16k-common",
)
_MODEL_FILE_SUFFIXES = {".pt", ".pth", ".bin", ".onnx", ".safetensors"}
_MODEL_META_NAMES = {"configuration.json", "config.yaml", "model.pb"}


@dataclass(slots=True)
class GpuModelsStatus:
    """Availability and background download state of FunASR/ModelScope GPU models."""

    asr_ready: bool
    punc_ready: bool
    speaker_ready: bool
    all_ready: bool
    cache_dir: str
    downloading: bool = False
    last_error: str | None = None
    stage_message: str = ""


def probe_nvidia_hardware() -> tuple[bool, str | None]:
    """Detect NVIDIA GPU hardware via nvidia-smi even before PyTorch CUDA is installed."""
    try:
        proc = subprocess.run(
            ["nvidia-smi", "--query-gpu=name", "--format=csv,noheader"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=2.5,
            check=False,
        )
        if proc.returncode == 0:
            lines = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
            if lines:
                return True, lines[0]
    except Exception:
        pass
    return False, None


def resolve_modelscope_cache_dir(cache_dir: str | Path | None = None) -> Path:
    """Resolve the ModelScope cache root directory."""
    if cache_dir is not None:
        return Path(cache_dir)
    env_cache = os.environ.get("MODELSCOPE_CACHE", "").strip()
    if env_cache:
        return Path(env_cache)
    return Path.home() / ".cache" / "modelscope"


def _dir_has_model_payload(directory: Path) -> bool:
    """Return True if a cached model directory contains actual model weights or metadata."""
    try:
        for child in directory.iterdir():
            if child.is_file() and child.stat().st_size > 0:
                if child.suffix.lower() in _MODEL_FILE_SUFFIXES or child.name in _MODEL_META_NAMES:
                    return True
    except OSError:
        return False
    return False


def _collect_candidate_dirs(root: Path, max_depth: int = 3) -> list[Path]:
    """Collect subdirectories up to max_depth under ModelScope hub root."""
    if not root.is_dir():
        return []
    found: list[Path] = []
    queue: list[tuple[Path, int]] = [(root, 0)]
    while queue:
        current, depth = queue.pop(0)
        if depth > 0:
            found.append(current)
        if depth >= max_depth:
            continue
        try:
            for item in current.iterdir():
                if item.is_dir():
                    queue.append((item, depth + 1))
        except OSError:
            continue
    return found


def _matches_keywords(candidate_dirs: list[Path], keywords: tuple[str, ...]) -> bool:
    """Return True when any cached model folder matches one of the keywords and has payload."""
    lowered_keys = [k.lower() for k in keywords if k]
    for folder in candidate_dirs:
        folder_key = folder.name.lower()
        rel_key = folder.as_posix().lower()
        if any(kw in folder_key or rel_key.endswith(f"/{kw}") for kw in lowered_keys):
            if _dir_has_model_payload(folder):
                return True
    return False


def inspect_gpu_models(
    cache_dir: str | Path | None = None,
    asr_model: str = "paraformer-zh",
    punc_model: str = "ct-punc",
    speaker_model: str = "iic/speech_campplus_sv_zh-cn_16k-common",
) -> GpuModelsStatus:
    """Inspect whether FunASR ASR, punctuation, and CAM++ models exist in ModelScope cache."""
    resolved_cache = resolve_modelscope_cache_dir(cache_dir)
    hub_root = resolved_cache / "hub"
    candidate_dirs = _collect_candidate_dirs(hub_root, max_depth=3)

    asr_keys = (asr_model, asr_model.split("/")[-1], *GPU_ASR_MODEL_KEYWORDS)
    punc_keys = (punc_model, punc_model.split("/")[-1], *GPU_PUNC_MODEL_KEYWORDS)
    spk_keys = (speaker_model, speaker_model.split("/")[-1], *GPU_SPEAKER_MODEL_KEYWORDS)

    asr_ready = _matches_keywords(candidate_dirs, asr_keys)
    punc_ready = _matches_keywords(candidate_dirs, punc_keys)
    speaker_ready = _matches_keywords(candidate_dirs, spk_keys)

    marker_path = resolved_cache / "txhy_gpu_models_ready.json"
    if marker_path.is_file():
        try:
            marker = json.loads(marker_path.read_text(encoding="utf-8"))
            asr_ready = asr_ready or bool(marker.get("asr_ready"))
            punc_ready = punc_ready or bool(marker.get("punc_ready"))
            speaker_ready = speaker_ready or bool(marker.get("speaker_ready"))
        except Exception:
            pass

    return GpuModelsStatus(
        asr_ready=asr_ready,
        punc_ready=punc_ready,
        speaker_ready=speaker_ready,
        all_ready=asr_ready and punc_ready and speaker_ready,
        cache_dir=str(resolved_cache),
    )


def _sanitize_batch_value(value: str | Path) -> str:
    """Strip unsafe characters from paths embedded into Windows batch scripts."""
    raw = str(value).strip()
    for ch in ('"', "\r", "\n", "&", "|", "<", ">", "^"):
        raw = raw.replace(ch, "")
    return raw


def build_gpu_install_commands(mirror: Literal["cn", "official"] = "cn") -> list[str]:
    """Return human-readable pip commands for installing GPU dependencies."""
    torch_cmd = (
        f'pip install --upgrade torch torchaudio --index-url {PYTORCH_CU128_INDEX_URL}'
    )
    if mirror == "cn":
        funasr_cmd = (
            f'pip install --upgrade funasr modelscope "numpy>=1.26.4,<2.3.0" '
            f'-i {CN_PYPI_MIRROR_URL} --trusted-host pypi.tuna.tsinghua.edu.cn'
        )
    else:
        funasr_cmd = 'pip install --upgrade funasr modelscope "numpy>=1.26.4,<2.3.0"'
    return [torch_cmd, funasr_cmd]


def build_gpu_install_script(
    python_exe: str | Path | None = None,
    project_root: str | Path | None = None,
    mirror: Literal["cn", "official"] = "cn",
    download_models: bool = True,
) -> str:
    """Generate a UTF-8 CRLF Windows batch script for one-click GPU dependency & model setup."""
    safe_python = _sanitize_batch_value(python_exe) if python_exe else ""
    safe_root = _sanitize_batch_value(project_root) if project_root else ""

    if mirror == "cn":
        pip_mirror_args = f"-i {CN_PYPI_MIRROR_URL} --trusted-host pypi.tuna.tsinghua.edu.cn"
        mirror_label = "国内清华镜像加速 + PyTorch CUDA 12.8"
    else:
        pip_mirror_args = ""
        mirror_label = "PyPI 官方源 + PyTorch CUDA 12.8"

    lines: list[str] = [
        "@echo off",
        "chcp 65001 >nul",
        "setlocal",
        "echo ============================================================",
        "echo   AI 会议笔记 - 独显大模型 (GPU) 一键安装向导",
        f"echo   安装源模式：{mirror_label}",
        "echo ============================================================",
        "echo.",
        "echo [提示] 安装前请确保已关闭正在运行的 AI 会议笔记窗口，避免文件占用。",
        "echo.",
    ]

    if safe_root:
        lines.extend([
            f'if exist "{safe_root}\\main.py" (',
            f'  cd /d "{safe_root}"',
            ") else (",
            '  cd /d "%~dp0"',
            ")",
        ])
    else:
        lines.append('cd /d "%~dp0"')

    if safe_python:
        lines.extend([
            f'set "PYTHON={safe_python}"',
            'if not exist "%PYTHON%" set "PYTHON=%USERPROFILE%\\.conda\\envs\\txhy-summary\\python.exe"',
        ])
    else:
        lines.append('set "PYTHON=%USERPROFILE%\\.conda\\envs\\txhy-summary\\python.exe"')

    lines.extend([
        'if not exist "%PYTHON%" (',
        '  echo [ERROR] 未找到独立环境 txhy-summary: "%PYTHON%"',
        "  echo 请先按 README 创建 txhy-summary Conda 环境后再运行本脚本。",
        '  if not defined TXHY_NO_PAUSE pause',
        "  exit /b 1",
        ")",
        'echo 使用 Python 环境: "%PYTHON%"',
        "echo.",
        "echo [1/4] 检查并升级 pip...",
        f'"%PYTHON%" -m pip install --upgrade pip {pip_mirror_args}'.strip(),
        "if errorlevel 1 (",
        "  echo [WARN] pip 升级失败，将尝试使用当前 pip 继续安装...",
        ")",
        "echo.",
        "echo [2/4] 安装 PyTorch CUDA 12.8 加速引擎 (约 2.5GB，请保持网络畅通耐心等待)...",
        f'"%PYTHON%" -m pip install --upgrade torch torchaudio --index-url {PYTORCH_CU128_INDEX_URL}',
        "if errorlevel 1 (",
        "  echo [ERROR] PyTorch CUDA 安装失败，请检查网络连接或重试。",
        '  if not defined TXHY_NO_PAUSE pause',
        "  exit /b 1",
        ")",
        "echo.",
        "echo [3/4] 安装 FunASR 与 ModelScope 大模型推理框架...",
        f'"%PYTHON%" -m pip install --upgrade funasr modelscope "numpy>=1.26.4,<2.3.0" {pip_mirror_args}'.strip(),
        "if errorlevel 1 (",
        "  echo [ERROR] FunASR / ModelScope 安装失败，请检查网络或尝试切换安装源。",
        '  if not defined TXHY_NO_PAUSE pause',
        "  exit /b 1",
        ")",
    ])

    if download_models:
        lines.extend([
            "echo.",
            "echo [4/4] 预下载独显大模型权重 (Paraformer-zh + ct-punc + CAM++) 并校验 CUDA...",
            'if exist "src\\shared\\gpu_installer.py" (',
            '  "%PYTHON%" -m src.shared.gpu_installer --precache',
            ") else (",
            '  "%PYTHON%" -c "import torch, funasr; print(\'CUDA_AVAILABLE=\', torch.cuda.is_available()); print(\'FUNASR_READY=True\')"',
            ")",
            "if errorlevel 1 (",
            "  echo [WARN] 依赖已安装，但模型预下载未完全成功；你仍可启动软件后在界面内一键下载独显模型。",
            ")",
        ])

    lines.extend([
        "echo.",
        "echo [验证] 正在校验显卡 CUDA 与 FunASR 环境...",
        '"%PYTHON%" -c "import torch, funasr; cuda_ok = torch.cuda.is_available(); gpu = torch.cuda.get_device_name(0) if cuda_ok else \'未检测到CUDA\'; print(f\'[OK] funasr 已就绪 | CUDA={cuda_ok} | GPU={gpu}\')"',
        "if errorlevel 1 (",
        "  echo [ERROR] 环境校验未通过，请查看上方报错信息。",
        '  if not defined TXHY_NO_PAUSE pause',
        "  exit /b 1",
        ")",
        "echo.",
        "echo ============================================================",
        "echo   安装完成！现在请重新双击 start.bat 启动 AI 会议笔记，",
        "echo   在界面顶部或「API & 声纹库」中切换为「独显大模型 (GPU)」即可使用。",
        "echo ============================================================",
        'if not defined TXHY_NO_PAUSE pause',
        "exit /b 0",
    ])

    return "\r\n".join(lines) + "\r\n"


def _default_funasr_precache(
    asr_model: str,
    punc_model: str,
    speaker_model: str,
    stage_cb: Callable[[str], None],
) -> None:
    """Download and cache FunASR ASR, punctuation, and CAM++ models via AutoModel."""
    from funasr import AutoModel

    stage_cb("正在后台下载语音识别与标点大模型 (paraformer-zh + ct-punc)...")
    AutoModel(
        model=asr_model,
        punc_model=punc_model,
        device="cpu",
        disable_update=True,
    )
    stage_cb("正在后台下载独显声纹大模型 (CAM++)...")
    AutoModel(
        model=speaker_model,
        device="cpu",
        disable_update=True,
    )


def _compute_dir_size_bytes(root: Path, exclude_names: set[str] | None = None) -> int:
    """Safely sum file sizes under root directory, ignoring missing or transient files."""
    if not root.exists():
        return 0
    total = 0
    excluded = exclude_names or set()
    try:
        for entry in root.rglob("*"):
            try:
                if entry.is_file() and entry.name not in excluded:
                    total += entry.stat().st_size
            except OSError:
                continue
    except OSError:
        return total
    return total


class GpuModelDownloadManager:
    """Coordinates background pre-downloading of FunASR / ModelScope GPU models."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.downloading = False
        self.last_error: str | None = None
        self.stage_message: str = ""
        self.progress_tracker = DownloadProgressTracker()

    def get_progress(self) -> dict[str, Any]:
        """Return a thread-safe snapshot of GPU model download progress."""
        return self.progress_tracker.snapshot()

    def download_models(
        self,
        asr_model: str = "paraformer-zh",
        punc_model: str = "ct-punc",
        speaker_model: str = "iic/speech_campplus_sv_zh-cn_16k-common",
        cache_dir: str | Path | None = None,
        loader_fn: Callable[[str, str, str, Callable[[str], None]], None] | None = None,
    ) -> GpuModelsStatus:
        """Synchronously download GPU models (intended to run in a FastAPI background task)."""
        with self._lock:
            if self.downloading:
                raise RuntimeError("独显大模型正在下载中，请勿重复启动。")
            self.downloading = True
            self.last_error = None
            self.stage_message = "正在准备下载独显大模型权重..."

        resolved_cache = resolve_modelscope_cache_dir(cache_dir)
        old_env = os.environ.get("MODELSCOPE_CACHE")
        if cache_dir is not None:
            resolved_cache.mkdir(parents=True, exist_ok=True)
            os.environ["MODELSCOPE_CACHE"] = str(resolved_cache)

        baseline_bytes = _compute_dir_size_bytes(resolved_cache, {"txhy_gpu_models_ready.json"})
        self.progress_tracker.start(
            total_items=2,
            stage_message="正在准备下载独显大模型权重...",
        )
        self.progress_tracker.begin_item(
            "Paraformer-zh + ct-punc",
            stage_message="正在准备下载语音识别与标点大模型...",
        )
        speaker_stage_started = False

        def _set_stage(msg: str) -> None:
            nonlocal speaker_stage_started
            with self._lock:
                self.stage_message = msg
            if ("声纹" in msg or "CAM++" in msg) and not speaker_stage_started:
                speaker_stage_started = True
                self.progress_tracker.complete_item()
                self.progress_tracker.set_phase(
                    "downloading",
                    stage_message=msg,
                    current_file="CAM++ 独显声纹大模型",
                )
            else:
                self.progress_tracker.set_stage_message(msg)

        stop_monitor = threading.Event()

        def _monitor_cache() -> None:
            while not stop_monitor.wait(0.4):
                current_bytes = _compute_dir_size_bytes(
                    resolved_cache,
                    {"txhy_gpu_models_ready.json"},
                )
                delta = max(0, current_bytes - baseline_bytes)
                self.progress_tracker.set_absolute_bytes(delta)

        monitor_thread = threading.Thread(
            target=_monitor_cache,
            name="gpu-model-cache-monitor",
            daemon=True,
        )
        monitor_thread.start()

        try:
            runner = loader_fn or _default_funasr_precache
            runner(asr_model, punc_model, speaker_model, _set_stage)
            resolved_cache.mkdir(parents=True, exist_ok=True)
            marker_path = resolved_cache / "txhy_gpu_models_ready.json"
            marker_path.write_text(
                json.dumps(
                    {
                        "asr_ready": True,
                        "punc_ready": True,
                        "speaker_ready": True,
                        "asr_model": asr_model,
                        "punc_model": punc_model,
                        "speaker_model": speaker_model,
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            final_bytes = _compute_dir_size_bytes(resolved_cache, {"txhy_gpu_models_ready.json"})
            self.progress_tracker.set_absolute_bytes(max(0, final_bytes - baseline_bytes))
            done_msg = "独显大模型权重已全部下载并缓存就绪。"
            with self._lock:
                self.stage_message = done_msg
            self.progress_tracker.finish(done_msg)
            return inspect_gpu_models(resolved_cache, asr_model, punc_model, speaker_model)
        except Exception as exc:
            self.last_error = str(exc)
            with self._lock:
                self.stage_message = ""
            self.progress_tracker.fail(f"下载失败：{exc}")
            logger.exception("GPU model pre-download failed: %s", exc)
            raise
        finally:
            stop_monitor.set()
            monitor_thread.join(timeout=1.5)
            if cache_dir is not None:
                if old_env is None:
                    os.environ.pop("MODELSCOPE_CACHE", None)
                else:
                    os.environ["MODELSCOPE_CACHE"] = old_env
            with self._lock:
                self.downloading = False


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="GPU setup & FunASR model precache helper")
    parser.add_argument("--precache", action="store_true", help="Pre-download FunASR GPU models")
    args = parser.parse_args(argv)

    if args.precache:
        from src.shared.config import load_config

        cfg = load_config()
        mgr = GpuModelDownloadManager()
        status = mgr.download_models(
            asr_model=cfg.asr.funasr_model,
            punc_model=cfg.asr.funasr_punc_model,
            speaker_model=cfg.speaker.campp_model,
        )
        print(
            f"[OK] GPU models cached in {status.cache_dir} "
            f"(asr={status.asr_ready}, punc={status.punc_ready}, speaker={status.speaker_ready})"
        )
        return 0
    return 0


if __name__ == "__main__":
    sys.exit(_main())
