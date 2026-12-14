# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for TXHYMeetingSummary headless FastAPI/ASR/MCP sidecar (--onedir)."""

from pathlib import Path
import sys
from PyInstaller.utils.hooks import collect_all, collect_submodules

PROJECT_ROOT = Path(SPECPATH).resolve().parent

datas = [
    (str(PROJECT_ROOT / "frontend" / "dist"), "frontend/dist"),
    (str(PROJECT_ROOT / "web"), "web"),
    (str(PROJECT_ROOT / "config.example.yaml"), "."),
    (str(PROJECT_ROOT / "release-notes.md"), "."),
]
binaries = []
hiddenimports = [
    "src.mcp_stdio",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
]

audio_pkgs = ("sherpa_onnx", "pyaudiowpatch", "_soundfile_data") if sys.platform == "win32" else ("sherpa_onnx", "sounddevice", "_sounddevice_data", "_soundfile_data")
for pkg in audio_pkgs:
    try:
        pkg_datas, pkg_bins, pkg_hidden = collect_all(pkg)
    except Exception:
        continue
    datas += pkg_datas
    binaries += pkg_bins
    hiddenimports += pkg_hidden

if sys.platform == "darwin":
    tap_helper = PROJECT_ROOT / "build" / "macos" / "txhy-audio-tap"
    if tap_helper.is_file():
        binaries.append((str(tap_helper), "."))

hiddenimports += collect_submodules("pydantic")

a = Analysis(
    [str(PROJECT_ROOT / "main.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "torch",
        "torchaudio",
        "torchvision",
        "funasr",
        "modelscope",
        "pytest",
        "tkinter",
        "matplotlib",
        "IPython",
    ],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="txhy-server",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="txhy-server",
)
