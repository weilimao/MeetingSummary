"""Unit and behavioral tests for Windows launcher script start.bat."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from collections.abc import Iterator
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
START_BAT_PATH = PROJECT_ROOT / "start.bat"
UTF8_BOM = b"\xef\xbb\xbf"
CRLF = b"\r\n"


@pytest.fixture
def sandbox_dir() -> Iterator[Path]:
    """Create an isolated temporary directory and clean it up after each test."""
    temp_path = Path(tempfile.mkdtemp(prefix="txhy_start_bat_test_"))
    try:
        yield temp_path
    finally:
        shutil.rmtree(temp_path, ignore_errors=True)


def _write_crlf_utf8(path: Path, text: str) -> None:
    """Write text as UTF-8 without BOM using strict CRLF line endings."""
    normalized = text.replace("\r\n", "\n").replace("\n", "\r\n")
    path.write_bytes(normalized.encode("utf-8"))


def _run_cmd_batch(
    bat_path: Path,
    cwd: Path,
    env_overrides: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Execute a Windows batch file via cmd.exe and capture UTF-8 output."""
    env = os.environ.copy()
    if env_overrides:
        env.update(env_overrides)
    return subprocess.run(
        ["cmd.exe", "/c", str(bat_path)],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=30,
        check=False,
    )


def test_start_bat_encoding_and_crlf() -> None:
    """Verify start.bat uses UTF-8 without BOM and strict CRLF line endings."""
    assert START_BAT_PATH.is_file(), f"Missing launcher script: {START_BAT_PATH}"
    raw = START_BAT_PATH.read_bytes()

    assert not raw.startswith(UTF8_BOM), "start.bat must not contain UTF-8 BOM"
    decoded = raw.decode("utf-8")

    assert CRLF in raw, "start.bat must use CRLF line endings"
    for idx, byte in enumerate(raw):
        if byte == 0x0A:
            assert idx > 0 and raw[idx - 1] == 0x0D, (
                f"Found bare LF byte at offset {idx}; cmd.exe requires CRLF for UTF-8 batch files"
            )

    assert "chcp 65001 >nul" in decoded
    assert 'cd /d "%~dp0"' in decoded


def test_start_bat_missing_python_branch(sandbox_dir: Path) -> None:
    """Verify error message and exit code 1 when the Conda python path does not exist."""
    original = START_BAT_PATH.read_text(encoding="utf-8")
    missing_python = sandbox_dir / "nonexistent_env" / "python.exe"

    patched = original.replace(
        r'set "PYTHON=%USERPROFILE%\.conda\envs\txhy-summary\python.exe"',
        f'set "PYTHON={missing_python}"',
    ).replace("  pause\n", "  rem pause\n").replace("  pause\r\n", "  rem pause\r\n")

    test_bat = sandbox_dir / "start_missing_test.bat"
    _write_crlf_utf8(test_bat, patched)

    result = _run_cmd_batch(test_bat, cwd=sandbox_dir)
    combined_output = f"{result.stdout}\n{result.stderr}"

    assert result.returncode == 1
    assert "[ERROR] 未找到独立环境 txhy-summary" in result.stdout
    assert "不是内部或外部命令" not in combined_output
    assert "is not recognized" not in combined_output


def test_start_bat_dev_mode_launches_vite_and_python(sandbox_dir: Path) -> None:
    """Verify dev mode launches Vite (npm run dev) in frontend/ and Python main.py."""
    expected_python = (
        Path(os.environ["USERPROFILE"]) / ".conda" / "envs" / "txhy-summary" / "python.exe"
    )
    assert expected_python.is_file(), f"Expected Conda python missing: {expected_python}"

    nested_dir = sandbox_dir / "launcher_dir"
    (nested_dir / "frontend" / "node_modules").mkdir(parents=True, exist_ok=True)
    bin_dir = sandbox_dir / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    mock_npm = bin_dir / "npm.cmd"
    _write_crlf_utf8(mock_npm, "@echo off\r\necho MOCK_NPM_CWD=%CD%\r\necho MOCK_NPM_ARGS=%*\r\n")

    original = START_BAT_PATH.read_text(encoding="utf-8")
    patched = (
        original.replace(
            'powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }" >nul 2>nul',
            "cmd /c exit /b 1",
        )
        .replace(
            'start "TXHY-Vite-Dev" /min /d "%~dp0frontend" cmd /c "npm run dev -- --strictPort"',
            'pushd "%~dp0frontend" & call npm run dev -- --strictPort & popd',
        )
        .replace(
            '"%PYTHON%" main.py',
            '"%PYTHON%" -c "import os, sys; print(\'MOCK_CWD=\' + os.getcwd()); '
            'print(\'MOCK_ARG=\' + sys.argv[1])" main.py',
        )
    )

    test_bat = nested_dir / "start_dev_test.bat"
    _write_crlf_utf8(test_bat, patched)

    result = _run_cmd_batch(
        test_bat,
        cwd=sandbox_dir,
        env_overrides={
            "TXHY_NO_BROWSER": "1",
            "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}",
        },
    )
    combined_output = f"{result.stdout}\n{result.stderr}"

    assert result.returncode == 0, combined_output
    assert "启动 AI 会议笔记（开发热更新模式）: http://localhost:5173/static/" in result.stdout
    assert f"MOCK_NPM_CWD={nested_dir / 'frontend'}".lower() in result.stdout.lower()
    assert "MOCK_NPM_ARGS=run dev -- --strictPort" in result.stdout
    assert f"MOCK_CWD={nested_dir}".lower() in result.stdout.lower()
    assert "MOCK_ARG=main.py" in result.stdout
    assert "系统找不到指定的路径" not in combined_output
    assert "The system cannot find the path specified" not in combined_output
    assert "不是内部或外部命令" not in combined_output
    assert "is not recognized" not in combined_output


def test_start_bat_fallback_when_node_modules_missing(sandbox_dir: Path) -> None:
    """Verify start.bat falls back to static dist mode when frontend/node_modules is missing."""
    expected_python = (
        Path(os.environ["USERPROFILE"]) / ".conda" / "envs" / "txhy-summary" / "python.exe"
    )
    assert expected_python.is_file(), f"Expected Conda python missing: {expected_python}"

    nested_dir = sandbox_dir / "fallback_dir"
    nested_dir.mkdir(parents=True, exist_ok=True)

    original = START_BAT_PATH.read_text(encoding="utf-8")
    patched = original.replace(
        '"%PYTHON%" main.py',
        '"%PYTHON%" -c "import os, sys; print(\'MOCK_CWD=\' + os.getcwd()); '
        'print(\'MOCK_ARG=\' + sys.argv[1])" main.py',
    )

    test_bat = nested_dir / "start_fallback_test.bat"
    _write_crlf_utf8(test_bat, patched)

    result = _run_cmd_batch(
        test_bat,
        cwd=sandbox_dir,
        env_overrides={"TXHY_NO_BROWSER": "1"},
    )
    combined_output = f"{result.stdout}\n{result.stderr}"

    assert result.returncode == 0, combined_output
    assert "回退至静态构建模式: http://127.0.0.1:8765" in result.stdout
    assert f"MOCK_CWD={nested_dir}".lower() in result.stdout.lower()
    assert "MOCK_ARG=main.py" in result.stdout
    assert "不是内部或外部命令" not in combined_output
    assert "is not recognized" not in combined_output
