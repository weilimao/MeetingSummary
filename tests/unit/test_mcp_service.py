"""Unit tests for MeetingMcpService JSON-RPC protocol and summary tools."""

from __future__ import annotations

from pathlib import Path
from typing import AsyncIterator

import pytest

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.core.mcp_service import MeetingMcpService
from src.core.summarizer import MeetingSummarizer
from src.shared.models import (
    AudioChannel,
    MeetingSession,
    MeetingStatus,
    MeetingSummary,
    TranscriptTurn,
)


class _MockLLM:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return "mock-gpt"

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        if "增量" in system_prompt or "本时段" in user_prompt:
            return "- 新增要点：接口联调确定在周三下午。"
        return "## 1. 核心结论\n- 全员确认周三联调、周五发布。"

    async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        yield "## 1. 核心结论\n- 全员确认周三联调、周五发布。"


def _seed_meeting(repo: SqliteStorageRepo) -> None:
    repo.create_meeting(
        MeetingSession(
            meeting_id="mtg_1",
            title="架构评审会",
            status=MeetingStatus.ENDED,
            started_at="2026-12-09T09:00:00Z",
            ended_at="2026-12-09T09:30:00Z",
        )
    )
    repo.create_meeting(
        MeetingSession(
            meeting_id="mtg_2",
            title="接口对齐会",
            status=MeetingStatus.ENDED,
            started_at="2026-12-09T10:00:00Z",
            ended_at="2026-12-09T10:20:00Z",
        )
    )
    repo.save_turn(
        TranscriptTurn(
            turn_id="t1",
            meeting_id="mtg_1",
            channel=AudioChannel.LOCAL_MIC,
            speaker_id="spk_1",
            speaker_name="张工",
            speaker_role="后端",
            text="接口联调排在周三下午。",
            start_ms=1000,
            end_ms=3000,
        )
    )
    repo.save_turn(
        TranscriptTurn(
            turn_id="t2",
            meeting_id="mtg_1",
            channel=AudioChannel.REMOTE_LOOPBACK,
            speaker_id="spk_2",
            speaker_name="李工",
            speaker_role="前端",
            text="收到，前端周四接入。",
            start_ms=4000,
            end_ms=6000,
        )
    )
    repo.save_turn(
        TranscriptTurn(
            turn_id="t3",
            meeting_id="mtg_2",
            channel=AudioChannel.REMOTE_LOOPBACK,
            speaker_id="spk_2",
            speaker_name="李工",
            speaker_role="前端",
            text="需要补充错误码文档。",
            start_ms=1000,
            end_ms=2500,
        )
    )
    repo.save_summary(
        MeetingSummary(
            meeting_id="mtg_1",
            is_incremental=False,
            content_markdown="## 完整纪要\n- 周三联调，周四前端接入。",
            model_used="mock-gpt",
            provider_used="openai",
            turn_count_covered=2,
            created_at="2026-12-09T09:31:00Z",
        )
    )
    repo.save_summary(
        MeetingSummary(
            meeting_id="mtg_1",
            is_incremental=True,
            content_markdown="### [00:00:01 - 00:00:04] 阶段增量纪要\n- 确定周三联调。",
            model_used="mock-gpt",
            provider_used="openai",
            turn_count_covered=2,
            created_at="2026-12-09T09:15:00Z",
        ),
        covered_turn_ids=["t1", "t2"],
    )
    repo.save_summary(
        MeetingSummary(
            meeting_id="mtg_2",
            is_incremental=True,
            content_markdown="### [00:00:01 - 00:00:02] 阶段增量纪要\n- 需补充错误码文档。",
            model_used="mock-gpt",
            provider_used="openai",
            turn_count_covered=1,
            created_at="2026-12-09T10:10:00Z",
        ),
        covered_turn_ids=["t3"],
    )


@pytest.mark.asyncio
async def test_mcp_handshake_and_summary_retrieval(tmp_path: Path) -> None:
    repo = SqliteStorageRepo(tmp_path / "meetings.db")
    repo.initialize()
    try:
        _seed_meeting(repo)
        llm = _MockLLM()
        summarizer = MeetingSummarizer(llm=llm, repo=repo)
        service = MeetingMcpService(repo=repo, summarizer=summarizer, export_dir=tmp_path / "exports")

        # 1. Initialize & notifications/initialized
        init_resp = await service.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}
        )
        assert init_resp is not None
        assert init_resp["result"]["protocolVersion"] == "2025-03-26"
        assert init_resp["result"]["serverInfo"]["name"] == "ai-meeting-summary"

        notif_resp = await service.handle_jsonrpc_message(
            {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        assert notif_resp is None

        # 2. List meetings with keyword filter
        list_resp = await service.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "list_meetings", "arguments": {"query": "架构"}},
            }
        )
        assert list_resp is not None
        meetings = list_resp["result"]["structuredContent"]["meetings"]
        assert len(meetings) == 1
        assert meetings[0]["meeting_id"] == "mtg_1"
        assert meetings[0]["has_final_summary"] is True
        assert meetings[0]["has_incremental_summary"] is True

        # 3. Get explicit final & incremental summaries for mtg_1
        final_resp = await service.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "get_meeting_summary",
                    "arguments": {"meeting_id": "mtg_1", "summary_type": "final"},
                },
            }
        )
        assert final_resp["result"]["structuredContent"]["summary_type"] == "final"
        assert "周三联调，周四前端接入" in final_resp["result"]["content"][0]["text"]

        inc_resp = await service.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "get_meeting_summary",
                    "arguments": {"meeting_id": "mtg_1", "summary_type": "incremental"},
                },
            }
        )
        assert inc_resp["result"]["structuredContent"]["summary_type"] == "incremental"
        assert "确定周三联调" in inc_resp["result"]["content"][0]["text"]

        # 4. Auto mode falls back to incremental when final is missing on latest meeting (mtg_2)
        auto_resp = await service.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {"name": "get_meeting_summary", "arguments": {"summary_type": "auto"}},
            }
        )
        sc = auto_resp["result"]["structuredContent"]
        assert sc["meeting_id"] == "mtg_2"
        assert sc["summary_type"] == "incremental"
        assert sc["fallback_used"] is True

        # 5. Both mode returns both final and incremental
        both_resp = await service.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "get_meeting_summary",
                    "arguments": {"meeting_id": "mtg_1", "summary_type": "both"},
                },
            }
        )
        assert both_resp["result"]["structuredContent"]["final_summary"] is not None
        assert both_resp["result"]["structuredContent"]["incremental_summary"] is not None
    finally:
        repo.close()


@pytest.mark.asyncio
async def test_mcp_generate_transcript_merged_and_resources(tmp_path: Path) -> None:
    repo = SqliteStorageRepo(tmp_path / "meetings.db")
    repo.initialize()
    published_events: list[dict] = []
    try:
        _seed_meeting(repo)
        llm = _MockLLM()
        summarizer = MeetingSummarizer(llm=llm, repo=repo)

        async def _publish(payload: dict) -> None:
            published_events.append(payload)

        export_dir = tmp_path / "exports"
        service = MeetingMcpService(
            repo=repo,
            summarizer=summarizer,
            export_dir=export_dir,
            summary_updated_publisher=_publish,
        )

        # Generate final summary for mtg_2 (which previously only had incremental)
        gen_resp = await service.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {
                    "name": "generate_meeting_summary",
                    "arguments": {"meeting_id": "mtg_2", "summary_type": "final", "detail_level": "compact"},
                },
            }
        )
        assert gen_resp["result"]["isError"] is False
        assert gen_resp["result"]["structuredContent"]["summary_type"] == "final"
        assert len(published_events) == 1
        assert list(export_dir.glob("*.md"))

        # Read transcript filtered by speaker
        tr_resp = await service.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "get_meeting_transcript",
                    "arguments": {"meeting_id": "mtg_1", "speaker_name": "张工"},
                },
            }
        )
        assert tr_resp["result"]["structuredContent"]["total"] == 1
        assert "周三下午" in tr_resp["result"]["content"][0]["text"]

        # Merged summaries
        merged_resp = await service.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "get_merged_summaries",
                    "arguments": {"meeting_ids": ["mtg_1", "mtg_2"], "prefer_kind": "incremental"},
                },
            }
        )
        assert merged_resp["result"]["isError"] is False
        assert len(merged_resp["result"]["structuredContent"]["sources"]) == 2

        # Read MCP resource
        res_resp = await service.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "resources/read",
                "params": {"uri": "meeting://mtg_1/summary/incremental"},
            }
        )
        assert "确定周三联调" in res_resp["result"]["contents"][0]["text"]

        # Missing meeting returns isError=True cleanly
        err_resp = await service.handle_jsonrpc_message(
            {
                "jsonrpc": "2.0",
                "id": 14,
                "method": "tools/call",
                "params": {"name": "get_meeting_summary", "arguments": {"meeting_id": "no_such_id"}},
            }
        )
        assert err_resp["result"]["isError"] is True
    finally:
        repo.close()
