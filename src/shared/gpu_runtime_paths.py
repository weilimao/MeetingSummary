"""Path resolution, custom location pointer, and safety checks for the managed GPU runtime."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import sys
from typing import Callable, Optional

from src.shared.paths import get_bootstrap_root, get_data_root

GPU_RUNTIME_DIR_NAME = "gpu_runtime"
GPU_RUNTIME_LOCATION_FILENAME = "gpu_runtime_location.json"
GPU_RUNTIME_MARKER_FILENAME = ".txhy_gpu_runtime"
GPU_RUNTIME_MANIFEST_FILENAME = "runtime_manifest.json"
GPU_WORKER_SCRIPT_FILENAME = "worker_server.py"
ENV_GPU_RUNTIME_DIR = "TXHY_GPU_RUNTIME_DIR"
MIN_REQUIRED_FREE_BYTES = 8 * 1024 * 1024 * 1024  # 8 GiB recommended headroom
MAX_RECOMMENDED_PATH_LEN = 80


@dataclass(slots=True)
class RuntimePathHealth:
    """Disk space and Windows path compatibility diagnostics for a runtime directory."""

    path: str
    free_bytes: int | None
    min_required_bytes: int
    has_non_ascii: bool
    is_too_long: bool
    disk_space_ok: bool
    warnings: list[str]


def get_gpu_runtime_location_file() -> Path:
    """Return the pointer JSON path storing user-selected custom GPU runtime directory."""
    return get_bootstrap_root() / GPU_RUNTIME_LOCATION_FILENAME


def get_default_gpu_runtime_dir() -> Path:
    """Return the default managed GPU runtime directory under the active writable data root."""
    return get_data_root() / GPU_RUNTIME_DIR_NAME


def load_custom_gpu_runtime_dir() -> Optional[Path]:
    """Read persisted GPU runtime directory unless TXHY_GPU_RUNTIME_DIR overrides it."""
    if os.getenv(ENV_GPU_RUNTIME_DIR, "").strip():
        return None
    loc_file = get_gpu_runtime_location_file()
    if not loc_file.is_file():
        return None
    try:
        payload = json.loads(loc_file.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            raw_dir = str(payload.get("runtime_dir") or "").strip()
            if raw_dir:
                return Path(raw_dir).expanduser().resolve()
    except Exception:
        return None
    return None


def save_custom_gpu_runtime_dir(target_dir: Optional[str | Path]) -> Optional[Path]:
    """Persist custom GPU runtime directory pointer, or clear it when passed None/empty."""
    loc_file = get_gpu_runtime_location_file()
    if target_dir is None or not str(target_dir).strip():
        if loc_file.exists():
            loc_file.unlink(missing_ok=True)
        return None

    resolved = Path(target_dir).expanduser().resolve()
    loc_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = loc_file.with_suffix(".json.tmp")
    tmp_file.write_text(
        json.dumps({"runtime_dir": str(resolved)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    tmp_file.replace(loc_file)
    return resolved


def get_gpu_runtime_dir(override: Optional[str | Path] = None) -> Path:
    """Resolve the active managed GPU runtime root directory."""
    if override is not None and str(override).strip():
        return Path(override).expanduser().resolve()
    env_dir = os.getenv(ENV_GPU_RUNTIME_DIR, "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    custom = load_custom_gpu_runtime_dir()
    if custom is not None:
        return custom
    return get_default_gpu_runtime_dir().resolve()


def get_gpu_python_dir(runtime_dir: Optional[Path] = None) -> Path:
    root = runtime_dir if runtime_dir is not None else get_gpu_runtime_dir()
    return root / "python"


def get_gpu_python_exe(runtime_dir: Optional[Path] = None) -> Path:
    py_dir = get_gpu_python_dir(runtime_dir)
    if sys.platform == "win32":
        return py_dir / "python.exe"
    return py_dir / "bin" / "python3"


def get_gpu_modelscope_cache_dir(runtime_dir: Optional[Path] = None) -> Path:
    root = runtime_dir if runtime_dir is not None else get_gpu_runtime_dir()
    return root / "modelscope_cache"


def get_gpu_manifest_path(runtime_dir: Optional[Path] = None) -> Path:
    root = runtime_dir if runtime_dir is not None else get_gpu_runtime_dir()
    return root / GPU_RUNTIME_MANIFEST_FILENAME


def get_gpu_marker_path(runtime_dir: Optional[Path] = None) -> Path:
    root = runtime_dir if runtime_dir is not None else get_gpu_runtime_dir()
    return root / GPU_RUNTIME_MARKER_FILENAME


def get_gpu_worker_script_path(runtime_dir: Optional[Path] = None) -> Path:
    root = runtime_dir if runtime_dir is not None else get_gpu_runtime_dir()
    return root / GPU_WORKER_SCRIPT_FILENAME


def find_existing_ancestor(target: Path) -> Path:
    """Walk upward from target until an existing directory is found for disk space probing."""
    cur = target.expanduser().resolve()
    while not cur.exists():
        parent = cur.parent
        if parent == cur:
            break
        cur = parent
    return cur


def check_runtime_path_health(
    target_dir: Optional[Path] = None,
    *,
    min_required_bytes: int = MIN_REQUIRED_FREE_BYTES,
    disk_usage_fn: Callable[[Path], shutil._ntuple_diskusage] = shutil.disk_usage,
) -> RuntimePathHealth:
    """Check free disk space, non-ASCII characters, and path length risks."""
    resolved = (target_dir or get_gpu_runtime_dir()).expanduser().resolve()
    raw_str = str(resolved)
    has_non_ascii = any(ord(ch) > 127 for ch in raw_str)
    is_too_long = len(raw_str) > MAX_RECOMMENDED_PATH_LEN

    free_bytes: int | None = None
    try:
        probe_dir = find_existing_ancestor(resolved)
        free_bytes = int(disk_usage_fn(probe_dir).free)
    except OSError:
        free_bytes = None

    disk_space_ok = free_bytes is None or free_bytes >= min_required_bytes
    warnings: list[str] = []
    if free_bytes is not None and free_bytes < min_required_bytes:
        avail_gb = round(free_bytes / (1024**3), 1)
        need_gb = round(min_required_bytes / (1024**3), 1)
        warnings.append(
            f"目标磁盘剩余空间不足（当前可用 {avail_gb} GB，建议至少 {need_gb} GB），请更换至空间更大的盘符。"
        )
    if has_non_ascii:
        warnings.append(
            "当前路径包含中文/非 ASCII 字符，部分 PyTorch/FunASR 原生组件可能出现兼容问题，建议改选纯英文短路径（例如 D:\\TXHYGpuRuntime）。"
        )
    if is_too_long:
        warnings.append(
            "当前路径较长，Windows 下解压 PyTorch 头文件可能触发路径长度限制，建议改选短路径（例如 D:\\TXHYGpuRuntime）。"
        )

    return RuntimePathHealth(
        path=raw_str,
        free_bytes=free_bytes,
        min_required_bytes=min_required_bytes,
        has_non_ascii=has_non_ascii,
        is_too_long=is_too_long,
        disk_space_ok=disk_space_ok,
        warnings=warnings,
    )
