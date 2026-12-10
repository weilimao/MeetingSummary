"""Unit tests for app version resolution, release notes loading and update checking."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from src.adapters.github_release import GitHubReleaseSource
from src.core.app_update import AppUpdateChecker, UpdateCheckError, select_installer_asset
from src.shared import version as version_mod
from src.shared.version import (
    DEFAULT_APP_VERSION,
    ENV_APP_VERSION,
    RELEASE_NOTES_FILENAME,
    build_app_info,
    compare_versions,
    get_app_version,
    is_newer_version,
    load_release_notes,
)


@pytest.mark.parametrize(
    ("a", "b", "expected"),
    [
        ("1.2.3", "1.2.3", 0),
        ("v1.2.4", "1.2.3", 1),
        ("1.2.3", "v1.10.0", -1),
        ("1.2", "1.2.0", 0),
        ("1.2.0", "1.2.0-beta.1", 1),
        ("1.2.0-beta.2", "1.2.0-beta.10", -1),
        ("1.2.0-alpha", "1.2.0-beta", -1),
        ("1.2.0+build.9", "1.2.0", 0),
    ],
)
def test_compare_versions(a: str, b: str, expected: int) -> None:
    assert compare_versions(a, b) == expected


def test_is_newer_version_edge_cases() -> None:
    assert is_newer_version("v0.2.0", "0.1.0") is True
    assert is_newer_version("0.1.0", "v0.1.0") is False
    assert is_newer_version("", "0.1.0") is False


def test_get_app_version_prefers_valid_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_APP_VERSION, " v2.3.4 ")
    assert get_app_version() == "2.3.4"
    monkeypatch.setenv(ENV_APP_VERSION, "not-a-version")
    assert get_app_version() == DEFAULT_APP_VERSION
    monkeypatch.delenv(ENV_APP_VERSION, raising=False)
    assert get_app_version() == DEFAULT_APP_VERSION


def test_build_app_info_links(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENV_APP_VERSION, "0.9.0")
    info = build_app_info()
    assert info["version"] == "0.9.0"
    assert info["repo"] == f"{version_mod.APP_REPO_OWNER}/{version_mod.APP_REPO_NAME}"
    assert info["releases_url"] == f"https://github.com/{info['repo']}/releases"
    assert info["packaged"] is False


def test_load_release_notes(tmp_path: Path) -> None:
    assert load_release_notes(tmp_path) == ""
    (tmp_path / RELEASE_NOTES_FILENAME).write_text("\ufeff### v0.1.0\n- 首发", encoding="utf-8")
    assert load_release_notes(tmp_path) == "### v0.1.0\n- 首发"


def test_repo_release_notes_file_is_bundled_and_readable() -> None:
    content = load_release_notes()
    assert f"v{DEFAULT_APP_VERSION}" in content


def test_select_installer_asset_prefers_windows_arch() -> None:
    assets = [
        {"name": "checksums.txt", "browser_download_url": "https://x/c"},
        {"name": "App-arm64-installer.exe", "browser_download_url": "https://x/arm"},
        {"name": "App-amd64-installer.exe", "browser_download_url": "https://x/amd"},
        {"name": "App-v1-windows-amd64-installer.exe", "browser_download_url": "https://x/win"},
    ]
    assert select_installer_asset(assets)["browser_download_url"] == "https://x/win"
    assert select_installer_asset(assets[:3])["browser_download_url"] == "https://x/amd"
    assert select_installer_asset(assets[:1]) is None


class _FakeSource:
    def __init__(self, payload: dict | None = None, error: Exception | None = None) -> None:
        self.payload = payload or {}
        self.error = error

    async def fetch_latest(self) -> dict:
        if self.error:
            raise self.error
        return self.payload


def test_checker_reports_update_and_latest() -> None:
    release = {
        "tag_name": "v0.2.0",
        "name": "v0.2.0",
        "body": "### v0.2.0\n- 新功能",
        "html_url": "https://github.com/o/r/releases/tag/v0.2.0",
        "assets": [{"name": "A-v0.2.0-windows-amd64-installer.exe", "browser_download_url": "https://x/a", "size": 42}],
    }
    result = asyncio.run(AppUpdateChecker(_FakeSource(release), "v0.1.0").check())
    assert result["has_update"] is True
    assert result["current_version"] == "0.1.0"
    assert result["latest_version"] == "0.2.0"
    assert result["asset_url"] == "https://x/a" and result["asset_size"] == 42

    same = asyncio.run(AppUpdateChecker(_FakeSource(release), "0.2.0").check())
    assert same["has_update"] is False

    with pytest.raises(UpdateCheckError):
        asyncio.run(AppUpdateChecker(_FakeSource({"tag_name": ""}), "0.1.0").check())


def test_github_release_source_maps_http_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        assert request.headers["User-Agent"]
        if path.startswith("/repos/ok/"):
            return httpx.Response(200, json={"tag_name": "v1.0.0", "assets": []})
        if path.startswith("/repos/missing/"):
            return httpx.Response(404, json={"message": "Not Found"})
        if path.startswith("/repos/limited/"):
            return httpx.Response(403, headers={"X-RateLimit-Remaining": "0"})
        return httpx.Response(500)

    transport = httpx.MockTransport(handler)

    def make(owner: str) -> GitHubReleaseSource:
        return GitHubReleaseSource(owner, "repo", api_base="https://api.test", transport=transport)

    assert asyncio.run(make("ok").fetch_latest())["tag_name"] == "v1.0.0"
    for owner, status in (("missing", 404), ("limited", 429), ("broken", 502)):
        with pytest.raises(UpdateCheckError) as exc_info:
            asyncio.run(make(owner).fetch_latest())
        assert exc_info.value.status_code == status
