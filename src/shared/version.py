"""Application version, release repository metadata and bundled release notes."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path
from typing import Optional

from src.shared.paths import get_bundle_root, is_frozen

logger = logging.getLogger(__name__)

# Fallback version for source runs; packaged builds receive the tag version from the desktop shell
# via TXHY_APP_VERSION (Wails ldflags -> sidecar env), keeping the Git tag as the single source of truth.
DEFAULT_APP_VERSION = "0.1.0"
ENV_APP_VERSION = "TXHY_APP_VERSION"

APP_REPO_OWNER = "weilimao"
APP_REPO_NAME = "MeetingSummary"
GITHUB_WEB_BASE = "https://github.com"
GITHUB_API_BASE = "https://api.github.com"
RELEASE_NOTES_FILENAME = "release-notes.md"
MAX_RELEASE_NOTES_BYTES = 512 * 1024

_VERSION_CORE_RE = re.compile(r"^\d+(\.\d+)*")


def normalize_version(version: Optional[str]) -> str:
    """Trim whitespace and a leading 'v'/'V' (e.g. ' v1.2.3 ' -> '1.2.3')."""
    return (version or "").strip().lstrip("vV")


def _split_version(version: str) -> tuple[list[int], str]:
    core_text = version.split("+", 1)[0]
    pre = ""
    if "-" in core_text:
        core_text, pre = core_text.split("-", 1)
    core: list[int] = []
    for part in core_text.split("."):
        try:
            core.append(max(int(part.strip()), 0))
        except ValueError:
            core.append(0)
    return core, pre


def _compare_prerelease(a: str, b: str) -> int:
    pa, pb = a.split("."), b.split(".")
    for x, y in zip(pa, pb):
        x_num, y_num = x.isdigit(), y.isdigit()
        if x_num and y_num:
            if int(x) != int(y):
                return 1 if int(x) > int(y) else -1
        elif x_num:
            return -1
        elif y_num:
            return 1
        elif x != y:
            return 1 if x > y else -1
    if len(pa) != len(pb):
        return 1 if len(pa) > len(pb) else -1
    return 0


def compare_versions(a: str, b: str) -> int:
    """Compare semantic versions: 1 if a > b, -1 if a < b, 0 if equal (pre-release < release)."""
    core_a, pre_a = _split_version(normalize_version(a))
    core_b, pre_b = _split_version(normalize_version(b))
    length = max(len(core_a), len(core_b))
    core_a += [0] * (length - len(core_a))
    core_b += [0] * (length - len(core_b))
    if core_a != core_b:
        return 1 if core_a > core_b else -1
    if not pre_a and not pre_b:
        return 0
    if not pre_a:
        return 1
    if not pre_b:
        return -1
    return _compare_prerelease(pre_a, pre_b)


def is_newer_version(latest: str, current: str) -> bool:
    """Return True when latest is strictly newer than current."""
    if not normalize_version(latest):
        return False
    return compare_versions(latest, current) > 0


def get_app_version() -> str:
    """Return the running app version (desktop-injected env first, then the source default)."""
    injected = normalize_version(os.getenv(ENV_APP_VERSION, ""))
    if injected and _VERSION_CORE_RE.match(injected):
        return injected
    if injected:
        logger.warning("忽略无效的 %s=%r，回退到默认版本号", ENV_APP_VERSION, injected)
    return DEFAULT_APP_VERSION


def get_repo_slug() -> str:
    """Return the GitHub 'owner/repo' slug that publishes releases."""
    return f"{APP_REPO_OWNER}/{APP_REPO_NAME}"


def build_app_info() -> dict:
    """Return version and repository links rendered on the About page."""
    repo_url = f"{GITHUB_WEB_BASE}/{get_repo_slug()}"
    return {
        "version": get_app_version(),
        "repo": get_repo_slug(),
        "repo_url": repo_url,
        "releases_url": f"{repo_url}/releases",
        "issues_url": f"{repo_url}/issues",
        "packaged": is_frozen(),
    }


def load_release_notes(bundle_root: Optional[Path] = None) -> str:
    """Read bundled release-notes.md (empty string when missing or unreadable)."""
    path = (bundle_root or get_bundle_root()) / RELEASE_NOTES_FILENAME
    try:
        if not path.is_file():
            return ""
        raw = path.read_bytes()[:MAX_RELEASE_NOTES_BYTES]
        return raw.decode("utf-8", errors="replace").lstrip("\ufeff").replace("\r\n", "\n")
    except OSError as exc:
        logger.warning("读取更新日志失败 %s: %s", path, exc)
        return ""
