"""GitHub Releases adapter fetching the latest published release metadata."""

from __future__ import annotations

import logging
from typing import Optional

import httpx

from src.core.app_update import UpdateCheckError
from src.shared.version import GITHUB_API_BASE

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT_SECONDS = 15.0
USER_AGENT = "TXHYMeetingSummary-Updater"


class GitHubReleaseSource:
    """Query GET /repos/{owner}/{repo}/releases/latest (honours HTTP(S)_PROXY via trust_env)."""

    def __init__(
        self,
        owner: str,
        repo: str,
        api_base: str = GITHUB_API_BASE,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self._url = f"{api_base.rstrip('/')}/repos/{owner}/{repo}/releases/latest"
        self._timeout = timeout
        self._transport = transport

    async def fetch_latest(self) -> dict:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": USER_AGENT,
        }
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                follow_redirects=True,
                trust_env=True,
                transport=self._transport,
            ) as client:
                resp = await client.get(self._url, headers=headers)
        except httpx.HTTPError as exc:
            logger.warning("连接 GitHub 检查更新失败: %s", exc)
            raise UpdateCheckError("无法连接 GitHub 检查更新，请检查网络或代理设置", 502) from exc

        if resp.status_code == 404:
            raise UpdateCheckError("仓库尚未发布任何正式版本", 404)
        if resp.status_code in (403, 429):
            if resp.status_code == 429 or resp.headers.get("X-RateLimit-Remaining") == "0":
                raise UpdateCheckError("GitHub API 访问频率受限，请稍后再试", 429)
            raise UpdateCheckError(f"GitHub 拒绝访问 (HTTP {resp.status_code})", 502)
        if resp.status_code != 200:
            raise UpdateCheckError(f"GitHub 返回异常状态 (HTTP {resp.status_code})", 502)
        try:
            payload = resp.json()
        except ValueError as exc:
            raise UpdateCheckError("解析版本信息失败", 502) from exc
        if not isinstance(payload, dict):
            raise UpdateCheckError("解析版本信息失败", 502)
        return payload
