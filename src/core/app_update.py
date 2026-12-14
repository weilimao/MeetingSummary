"""Release update checking for the browser / source-run mode (desktop builds use the Go updater)."""

from __future__ import annotations

from datetime import datetime, timezone
import logging
import platform
import sys
from typing import Optional

from src.shared.interfaces import ReleaseSource
from src.shared.version import is_newer_version, normalize_version

logger = logging.getLogger(__name__)

INSTALLER_KEYWORD = "installer"
INSTALLER_EXTENSION = ".exe"
MAC_INSTALLER_EXTENSIONS = (".dmg", ".zip")


def _detect_runtime_arch() -> str:
    machine = platform.machine().lower()
    if machine in ("arm64", "aarch64"):
        return "arm64"
    return "amd64"


class UpdateCheckError(Exception):
    """Raised when the latest release cannot be determined; carries an HTTP status hint."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _pick_darwin_asset(assets: list[dict], arch: str) -> Optional[dict]:
    """Pick the macOS release asset (.dmg preferred over .zip), matching architecture when present."""
    arch_aliases = ("arm64", "aarch64") if arch == "arm64" else ("amd64", "x86_64", "x64")
    best_score = -1
    best_asset: Optional[dict] = None
    for asset in assets or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name", "")).lower()
        url = str(asset.get("browser_download_url", "")).strip()
        if not url:
            continue
        is_dmg = name.endswith(".dmg")
        is_zip = name.endswith(".zip") and ("darwin" in name or "macos" in name or "mac" in name)
        if not (is_dmg or is_zip):
            continue
        has_platform = "darwin" in name or "macos" in name or "mac" in name
        has_arch = any(alias in name for alias in arch_aliases) or "universal" in name
        score = (4 if is_dmg else 1) + (8 if has_platform else 0) + (4 if has_arch else 0)
        if score > best_score:
            best_score = score
            best_asset = asset
    return best_asset


def select_installer_asset(
    assets: list[dict],
    arch: str = "amd64",
    platform_name: str = "windows",
) -> Optional[dict]:
    """Pick the installer asset for the given platform ('windows' or 'darwin') and CPU arch."""
    norm_platform = platform_name.lower()
    norm_arch = arch.lower()
    if norm_platform in ("darwin", "macos"):
        return _pick_darwin_asset(assets, norm_arch)
    if norm_platform not in ("win32", "windows"):
        return None

    arch_match: Optional[dict] = None
    any_match: Optional[dict] = None
    for asset in assets or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name", "")).lower()
        url = str(asset.get("browser_download_url", "")).strip()
        if not url or INSTALLER_KEYWORD not in name or not name.endswith(INSTALLER_EXTENSION):
            continue
        if norm_arch in name and "windows" in name:
            return asset
        if norm_arch in name and arch_match is None:
            arch_match = asset
        if any_match is None:
            any_match = asset
    return arch_match or any_match


class AppUpdateChecker:
    """Compare the running version against the latest published release."""

    def __init__(self, source: ReleaseSource, current_version: str) -> None:
        self._source = source
        self._current = normalize_version(current_version)

    @property
    def current_version(self) -> str:
        return self._current

    async def check(self) -> dict:
        release = await self._source.fetch_latest()
        latest = normalize_version(str(release.get("tag_name", "")))
        if not latest:
            raise UpdateCheckError("最新版本缺少有效的版本号标签", 502)

        asset = select_installer_asset(
            release.get("assets") or [],
            arch=_detect_runtime_arch(),
            platform_name=sys.platform,
        )
        has_update = is_newer_version(latest, self._current)
        logger.info("检查更新: 当前 v%s, 最新 v%s, 有更新=%s", self._current, latest, has_update)
        return {
            "current_version": self._current,
            "latest_version": latest,
            "has_update": has_update,
            "release_name": str(release.get("name") or ""),
            "release_notes": str(release.get("body") or ""),
            "release_url": str(release.get("html_url") or ""),
            "published_at": str(release.get("published_at") or ""),
            "asset_name": str(asset.get("name", "")) if asset else "",
            "asset_url": str(asset.get("browser_download_url", "")) if asset else "",
            "asset_size": int(asset.get("size") or 0) if asset else 0,
            "checked_at": datetime.now(timezone.utc).isoformat(),
        }
