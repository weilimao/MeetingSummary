"""Unit and API tests for Markdown rendering, safe export filenames, and download headers."""

from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
from urllib.parse import unquote

from fastapi.testclient import TestClient
import pytest

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.api.container import AppContainer
from src.api.server import create_app
from src.core.meeting_exporter import build_export_filename, save_meeting_archive
from src.core.speech_gate import SileroSpeechGate
from src.shared.config import AppConfig, StorageConfig
from src.shared.models import (
    AudioChannel,
    MeetingSession,
    MeetingStatus,
    MeetingSummary,
    TranscriptTurn,
)


def _make_sample_meeting(title: str = "周会: 产品/技术*评审?") -> MeetingSession:
    return MeetingSession(
        meeting_id="mtg_test_01",
        title=title,
        status=MeetingStatus.ENDED,
        started_at="2026-12-07T10:15:00+08:00",
        ended_at="2026-12-07T11:00:00+08:00",
    )


def test_build_export_filename_and_archive_sync(tmp_path: Path) -> None:
    meeting = _make_sample_meeting("2026 需求评审: V2/接口*")
    filename = build_export_filename(meeting)
    assert filename.startswith("20261207_2026_需求评审_V2_接口_")
    assert filename.endswith("_mtg_test_01.md")
    for bad in ['\\', '/', ':', '*', '?', '"', '<', '>', '|']:
        assert bad not in filename

    custom_name = build_export_filename(meeting, suffix="完整纪要", include_id=False)
    assert custom_name.endswith("_完整纪要.md")

    turn = TranscriptTurn(
        turn_id="t1",
        meeting_id=meeting.meeting_id,
        channel=AudioChannel.REMOTE_LOOPBACK,
        speaker_id="s1",
        speaker_name="张工",
        speaker_role="后端",
        text="确认导出格式统一为 Markdown。",
        start_ms=5000,
        end_ms=9000,
    )
    summary = MeetingSummary(
        meeting_id=meeting.meeting_id,
        is_incremental=False,
        content_markdown="## 1. 核心结论\n- 支持 **Markdown** 渲染与导出 [00:00:05]",
        model_used="mock-model",
        provider_used="openai",
        turn_count_covered=1,
    )

    first_path = save_meeting_archive(tmp_path, meeting, [turn], [summary])
    assert first_path.exists()
    content = first_path.read_text(encoding="utf-8")
    assert "## 完整会议纪要" in content
    assert "## 分角色逐字稿" in content

    meeting.title = "重命名后的会议主题"
    second_path = save_meeting_archive(tmp_path, meeting, [turn], [summary])
    assert second_path.exists()
    assert not first_path.exists()


def test_export_endpoint_download_headers_and_static_assets(tmp_path: Path) -> None:
    cfg = AppConfig(
        storage=StorageConfig(
            db_path=str(tmp_path / "export_test.db"),
            export_dir=str(tmp_path / "exports"),
        )
    )
    container = AppContainer.create(
        config=cfg,
        config_path=tmp_path / "config.yaml",
        speech_gate=SileroSpeechGate("unused.onnx", enabled=False),
    )
    meeting = _make_sample_meeting("腾讯会议纪要-架构评审")
    container.repo.create_meeting(meeting)
    container.repo.save_turn(
        TranscriptTurn(
            turn_id="t1",
            meeting_id=meeting.meeting_id,
            channel=AudioChannel.LOCAL_MIC,
            speaker_id="local_me",
            speaker_name="我",
            speaker_role="架构师",
            text="前端需要支持 Markdown 渲染与复制导出。",
            start_ms=1000,
            end_ms=4000,
        )
    )
    container.repo.save_summary(
        MeetingSummary(
            meeting_id=meeting.meeting_id,
            is_incremental=False,
            content_markdown="## 1. 决议\n- 已确认支持复制与导出",
            model_used="gpt-4o-mini",
            provider_used="openai",
            turn_count_covered=1,
        )
    )

    app = create_app(container=container)
    with TestClient(app) as client:
        # Backward-compatible plain export (no Content-Disposition attachment)
        plain_resp = client.get(f"/api/meetings/{meeting.meeting_id}/export")
        assert plain_resp.status_code == 200
        assert "content-disposition" not in plain_resp.headers
        assert "## 完整会议纪要" in plain_resp.text
        assert "前端需要支持 Markdown 渲染与复制导出。" in plain_resp.text

        # Attachment download mode
        dl_resp = client.get(f"/api/meetings/{meeting.meeting_id}/export?download=1")
        assert dl_resp.status_code == 200
        disp = dl_resp.headers.get("content-disposition", "")
        assert "attachment;" in disp
        assert f'filename="meeting_{meeting.meeting_id}.md"' in disp
        assert "filename*=UTF-8''" in disp
        encoded_part = disp.split("filename*=UTF-8''", 1)[1]
        assert "腾讯会议纪要-架构评审" in unquote(encoded_part)

        # Static web assets served properly with no-cache revalidation headers
        index_resp = client.get("/")
        assert index_resp.status_code == 200
        assert index_resp.headers.get("cache-control") == "no-cache, must-revalidate"
        index_html = index_resp.text

        import re

        asset_paths = re.findall(r'(/static/assets/[^"\']+)', index_html)
        assert asset_paths, "Expected built React JS/CSS assets in served index.html"
        for asset_path in asset_paths:
            resp = client.get(asset_path)
            assert resp.status_code == 200, f"Unexpected status for {asset_path}: {resp.status_code}"
            assert resp.headers.get("cache-control") == "no-cache, must-revalidate"


def test_frontend_markdown_renderer_and_xss_protection() -> None:
    node_bin = shutil.which("node")
    if not node_bin:
        pytest.skip("Node.js runtime not available")

    md_js = Path(__file__).resolve().parents[2] / "web" / "markdown.js"
    sample_md = "\n".join(
        [
            "## 1. 核心议题与关键细节",
            "",
            "**性质说明**：包含 `inline_code`、*斜体*、~~旧方案~~ 与 [文档](https://example.com/doc) [00:12:34]。",
            "",
            "> 引用背景说明",
            "",
            "- 一级要点",
            "  - 二级要点",
            "- [x] 已完成事项",
            "- [ ] 待办事项",
            "",
            "| 角色 | 任务 | 状态 |",
            "| :--- | :---: | ---: |",
            "| 张工 | 接口联调 | 完成 |",
            "",
            "```python",
            "print('<safe>')",
            "```",
            "",
            "---",
            "",
            "<script>alert(1)</script> [恶意](javascript:alert(2))",
        ]
    )

    script = r"""
const assert = require("node:assert/strict");
const renderer = require(process.env.MD_JS_PATH);
const sample = process.env.SAMPLE_MD;

const html = renderer.renderMarkdownToHtml(sample);
assert.match(html, /<h2 class="md-h md-h2">1\. 核心议题与关键细节<\/h2>/);
assert.match(html, /<strong>性质说明<\/strong>/);
assert.match(html, /<code class="md-inline-code">inline_code<\/code>/);
assert.match(html, /<em>斜体<\/em>/);
assert.match(html, /<del>旧方案<\/del>/);
assert.match(html, /<a class="md-link" href="https:\/\/example\.com\/doc"/);
assert.match(html, /<span class="md-ts">\[00:12:34\]<\/span>/);
assert.match(html, /<blockquote class="md-blockquote">/);
assert.match(html, /<ul class="md-list">.*<ul class="md-list">/s);
assert.match(html, /<li class="md-task-item"><input type="checkbox" disabled checked \/>/);
assert.match(html, /<table class="md-table">.*<th style="text-align:center">任务<\/th>/s);
assert.match(html, /<pre class="md-pre"><code>print\(&#39;&lt;safe&gt;&#39;\)<\/code><\/pre>/);
assert.match(html, /<hr class="md-hr" \/>/);

// XSS safety checks
assert.ok(!html.includes("<script>"));
assert.ok(html.includes("&lt;script&gt;alert(1)&lt;/script&gt;"));
assert.ok(!html.includes('href="javascript:'));

// Streaming unclosed code fence resilience
const streamingHtml = renderer.renderMarkdownToHtml("## Title\n```json\n{\"a\": 1}");
assert.match(streamingHtml, /<div class="md-code-lang">json<\/div>/);
assert.match(streamingHtml, /<pre class="md-pre"><code>\{&quot;a&quot;: 1\}<\/code><\/pre>/);

// Plain text helper
const plain = renderer.markdownToPlainText("## 标题\n- **加粗**内容 [链接](https://a.com)");
assert.ok(!plain.includes("##"));
assert.ok(!plain.includes("**"));
assert.ok(plain.includes("加粗内容"));
"""
    import os

    env = os.environ.copy()
    env["MD_JS_PATH"] = str(md_js)
    env["SAMPLE_MD"] = sample_md
    proc = subprocess.run(
        [node_bin, "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
        check=False,
    )
    assert proc.returncode == 0, f"Node test failed:\nSTDOUT: {proc.stdout}\nSTDERR: {proc.stderr}"
