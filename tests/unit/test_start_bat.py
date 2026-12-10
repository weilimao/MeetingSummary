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


def _run_cmd_batch(bat_path: Path, cwd: Path) -> subprocess.CompletedProcess[str]:
    """Execute a Windows batch file via cmd.exe and capture UTF-8 output."""
    return subprocess.run(
        ["cmd.exe", "/c", str(bat_path)],
        cwd=str(cwd),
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


def test_start_bat_valid_python_branch(sandbox_dir: Path) -> None:
    """Verify UTF-8 echo, cd /d %~dp0, and Python invocation succeed from an external cwd."""
    expected_python = (
        Path(os.environ["USERPROFILE"]) / ".conda" / "envs" / "txhy-summary" / "python.exe"
    )
    assert expected_python.is_file(), f"Expected Conda python missing: {expected_python}"

    original = START_BAT_PATH.read_text(encoding="utf-8")
    patched = original.replace(
        "start \"\" http://127.0.0.1:8765",
        "echo MOCK_BROWSER_OPEN",
    ).replace(
        '"%PYTHON%" main.py',
        '"%PYTHON%" -c "import os, sys; print(\'MOCK_CWD=\' + os.getcwd()); '
        'print(\'MOCK_ARG=\' + sys.argv[1])" main.py',
    )

    nested_dir = sandbox_dir / "launcher_dir"
    nested_dir.mkdir(parents=True, exist_ok=True)
    test_bat = nested_dir / "start_valid_test.bat"
    _write_crlf_utf8(test_bat, patched)

    result = _run_cmd_batch(test_bat, cwd=sandbox_dir)
    combined_output = f"{result.stdout}\n{result.stderr}"

    assert result.returncode == 0, combined_output
    assert "启动 AI 会议笔记（通用会议纪要助手）: http://127.0.0.1:8765" in result.stdout
    assert "MOCK_BROWSER_OPEN" in result.stdout
    assert f"MOCK_CWD={nested_dir}".lower() in result.stdout.lower()
    assert "MOCK_ARG=main.py" in result.stdout
    assert "系统找不到指定的路径" not in combined_output
    assert "The system cannot find the path specified" not in combined_output
    assert "不是内部或外部命令" not in combined_output
    assert "is not recognized" not in combined_output
