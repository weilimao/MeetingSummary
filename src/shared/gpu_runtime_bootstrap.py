"""Download, mirror fallback, zip extraction, and pip bootstrap helpers for GPU runtime."""

from __future__ import annotations

from collections import deque
import logging
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Callable, Optional
import zipfile
import httpx

from src.shared.download_progress import DownloadProgressTracker
from src.shared.gpu_runtime_paths import (
    get_gpu_modelscope_cache_dir,
    get_gpu_python_exe,
    get_gpu_runtime_dir,
)
from src.shared.gpu_worker_script import write_worker_script

logger = logging.getLogger(__name__)

PYTHON_EMBED_VERSION = "3.12.10"
PYTHON_EMBED_URLS_CN = (
    f"https://mirrors.huaweicloud.com/python/{PYTHON_EMBED_VERSION}/python-{PYTHON_EMBED_VERSION}-embed-amd64.zip",
    f"https://www.python.org/ftp/python/{PYTHON_EMBED_VERSION}/python-{PYTHON_EMBED_VERSION}-embed-amd64.zip",
)
PYTHON_EMBED_URLS_OFFICIAL = (
    f"https://www.python.org/ftp/python/{PYTHON_EMBED_VERSION}/python-{PYTHON_EMBED_VERSION}-embed-amd64.zip",
)
PYPI_SIMPLE_URLS_CN = (
    "https://pypi.tuna.tsinghua.edu.cn/simple",
    "https://mirrors.aliyun.com/pypi/simple",
    "https://pypi.org/simple",
)
PYPI_SIMPLE_URLS_OFFICIAL = ("https://pypi.org/simple",)
TORCH_CU128_URLS_CN = (
    "https://mirrors.aliyun.com/pytorch-wheels/cu128/",
    "https://mirror.nju.edu.cn/pytorch/whl/cu128/",
    "https://download.pytorch.org/whl/cu128",
)
TORCH_CU128_URLS_OFFICIAL = ("https://download.pytorch.org/whl/cu128",)

SMOKE_CHECK_CODE = """\
import json, sys, torch, torchaudio, funasr, modelscope, numpy
cuda_ok = bool(torch.cuda.is_available())
gpu_name = torch.cuda.get_device_name(0) if cuda_ok else None
cc = list(torch.cuda.get_device_capability(0)) if cuda_ok else None
archs = list(torch.cuda.get_arch_list()) if cuda_ok else []
kernel_ok = False
kernel_err = ""
if cuda_ok:
    try:
        _ = (torch.zeros(1, device="cuda") + 1).item()
        kernel_ok = True
    except Exception as exc:
        kernel_err = str(exc)
print("TXHY_PROBE=" + json.dumps({
    "python_version": ".".join(map(str, sys.version_info[:3])),
    "torch_version": torch.__version__,
    "cuda_version": torch.version.cuda,
    "cuda_available": cuda_ok,
    "kernel_ok": kernel_ok,
    "kernel_error": kernel_err,
    "gpu_name": gpu_name,
    "compute_capability": cc,
    "arch_list": archs,
    "funasr_version": getattr(funasr, "__version__", "installed"),
    "modelscope_version": getattr(modelscope, "__version__", "installed"),
}, ensure_ascii=False))
"""

_WHEEL_HREF_RE = re.compile(r'href="([^"]+pip-([0-9]+(?:\.[0-9]+)*)-py3-none-any\.whl[^"]*)"', re.I)
_VER_SPLIT_RE = re.compile(r"\d+")


def creation_flags() -> int:
    return getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0


def compute_dir_size_bytes(root: Path) -> int:
    if not root.exists():
        return 0
    total = 0
    try:
        for entry in root.rglob("*"):
            try:
                if entry.is_file():
                    total += entry.stat().st_size
            except OSError:
                continue
    except OSError:
        return total
    return total


def _parse_version_tuple(version_str: str) -> tuple[int, ...]:
    nums = [int(tok) for tok in _VER_SPLIT_RE.findall(version_str)]
    return tuple(nums) if nums else (0,)


def resolve_pip_wheel_url(simple_index_url: str, timeout: float = 30.0) -> str:
    """Fetch PEP 503 simple index for pip and return the latest py3-none-any wheel URL."""
    pkg_url = simple_index_url.rstrip("/") + "/pip/"
    candidates: list[tuple[tuple[int, ...], str]] = []
    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        resp = client.get(pkg_url, headers={"Accept": "application/vnd.pypi.simple.v1+json"})
        resp.raise_for_status()
        content_type = resp.headers.get("content-type", "").lower()
        if "json" in content_type:
            for item in resp.json().get("files", []):
                if item.get("yanked"):
                    continue
                filename = str(item.get("filename") or "")
                raw_url = str(item.get("url") or "")
                if filename.startswith("pip-") and filename.endswith("-py3-none-any.whl") and raw_url:
                    match = re.search(r"pip-([0-9]+(?:\.[0-9]+)*)-py3-none-any\.whl", filename, re.I)
                    if match:
                        full_url = str(httpx.URL(pkg_url).join(raw_url.split("#", 1)[0]))
                        candidates.append((_parse_version_tuple(match.group(1)), full_url))
        else:
            for href, ver in _WHEEL_HREF_RE.findall(resp.text):
                full_url = str(httpx.URL(pkg_url).join(href.split("#", 1)[0]))
                candidates.append((_parse_version_tuple(ver), full_url))
    if not candidates:
        raise RuntimeError(f"未在镜像源 {pkg_url} 找到可用的 pip wheel 包。")
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def safe_extract_zip(zip_path: Path, dest_dir: Path) -> None:
    """Extract zip safely while blocking path traversal entries."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    resolved_root = dest_dir.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            member_dest = (dest_dir / member.filename).resolve()
            if not member_dest.is_relative_to(resolved_root):
                raise ValueError(f"检测到不安全的压缩包路径: {member.filename}")
        zf.extractall(dest_dir)


def patch_embeddable_pth(python_dir: Path) -> Path:
    """Enable import site and Lib\\site-packages inside Python embeddable ._pth file."""
    pth_files = sorted(python_dir.glob("python*._pth"))
    if not pth_files:
        raise FileNotFoundError(f"未在 {python_dir} 找到 Python ._pth 配置文件。")
    pth_file = pth_files[0]
    out_lines: list[str] = []
    has_dot = has_site_packages = has_import_site = False
    for line in pth_file.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped == ".":
            has_dot = True
            out_lines.append(".")
        elif stripped.replace("/", "\\").lower() == "lib\\site-packages":
            has_site_packages = True
            out_lines.append("Lib\\site-packages")
        elif stripped in ("#import site", "import site"):
            if not has_import_site:
                out_lines.append("import site")
                has_import_site = True
        else:
            out_lines.append(line)
    if not has_dot:
        out_lines.append(".")
    if not has_site_packages:
        out_lines.append("Lib\\site-packages")
    if not has_import_site:
        out_lines.append("import site")
    pth_file.write_text("\n".join(out_lines) + "\n", encoding="utf-8")
    (python_dir / "Lib" / "site-packages").mkdir(parents=True, exist_ok=True)
    return pth_file


def stream_download_with_mirrors(
    urls: tuple[str, ...],
    dest_path: Path,
    tracker: DownloadProgressTracker,
    stage_message: str,
    timeout: float = 300.0,
) -> Path:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_suffix(dest_path.suffix + ".part")
    last_exc: Exception | None = None
    for idx, url in enumerate(urls):
        try:
            if idx > 0:
                tracker.reset_current_item(
                    stage_message=f"{stage_message}（切换备用镜像 {idx + 1}/{len(urls)}）"
                )
            with httpx.Client(timeout=timeout, follow_redirects=True) as client:
                with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    raw_len = resp.headers.get("content-length", "").strip()
                    total = int(raw_len) if raw_len.isdigit() and int(raw_len) > 0 else None
                    tracker.set_item_total(total)
                    with part_path.open("wb") as fh:
                        for chunk in resp.iter_bytes(chunk_size=1024 * 64):
                            if chunk:
                                fh.write(chunk)
                                tracker.advance_bytes(len(chunk))
            part_path.replace(dest_path)
            return dest_path
        except Exception as exc:
            last_exc = exc
            logger.warning("GPU runtime download attempt failed for %s: %s", url, exc)
            part_path.unlink(missing_ok=True)
    raise RuntimeError(f"下载 {dest_path.name} 失败：{last_exc}")


def run_managed_precache(
    asr_model: str,
    punc_model: str,
    speaker_model: str,
    stage_cb: Callable[[str], None],
    *,
    runtime_dir: Optional[Path] = None,
) -> None:
    """Download FunASR GPU models by running worker_server.py --precache in the managed runtime."""
    resolved = get_gpu_runtime_dir(runtime_dir)
    py_exe = get_gpu_python_exe(resolved)
    if not py_exe.is_file():
        raise RuntimeError("尚未安装独立 GPU 运行环境，请先在向导中点击「一键安装独显模块」。")
    worker_script = write_worker_script(resolved)
    cache_dir = get_gpu_modelscope_cache_dir(resolved)
    cache_dir.mkdir(parents=True, exist_ok=True)
    env = {
        **os.environ,
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
        "MODELSCOPE_CACHE": str(cache_dir),
    }
    proc = subprocess.Popen(
        [
            str(py_exe),
            str(worker_script),
            "--precache",
            "--asr-model",
            asr_model,
            "--punc-model",
            punc_model,
            "--speaker-model",
            speaker_model,
        ],
        cwd=str(resolved),
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=creation_flags(),
    )
    tail: deque[str] = deque(maxlen=40)
    assert proc.stdout is not None
    for line in proc.stdout:
        text = line.strip()
        if not text:
            continue
        tail.append(text)
        if text.startswith("[STAGE] "):
            stage_cb(text[len("[STAGE] ") :])
    rc = proc.wait()
    if rc != 0:
        detail = "\n".join(list(tail)[-6:])
        raise RuntimeError(f"独显大模型下载失败（退出码 {rc}）：{detail}")


def build_compatibility_warning(probe: dict) -> str:
    """Evaluate CUDA smoke-test results for driver or RTX 50-series sm_120 issues."""
    cc = probe.get("compute_capability")
    archs = probe.get("arch_list") or []
    if not probe.get("cuda_available"):
        return "依赖已安装，但未检测到可用 CUDA；请确认已安装最新 NVIDIA 显卡驱动。"
    if not probe.get("kernel_ok", True):
        return f"检测到显卡但 CUDA 内核测试失败（请升级 NVIDIA 驱动）：{probe.get('kernel_error') or ''}"
    if isinstance(cc, list) and len(cc) == 2 and cc[0] >= 12 and "sm_120" not in archs:
        return "当前 PyTorch 尚未包含 RTX 50 系列 sm_120 内核，请升级 NVIDIA 驱动或重装官方源 cu128。"
    return ""
