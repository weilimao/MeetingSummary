"""Unit tests for timestamped default naming and AI title generation."""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import AsyncIterator

import pytest

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.core.meeting_naming import (
    build_meeting_title_prompts,
    format_default_meeting_title,
    is_default_meeting_title,
    resolve_start_meeting_title,
    sample_dialogue_for_title,
    sanitize_generated_title,
)
from src.core.summarizer import MeetingSummarizer
from src.shared.models import (
    AudioChannel,
    MeetingSession,
    MeetingStatus,
    MeetingSummary,
    TranscriptTurn,
)


class _TitleMockLLM:
    def __init__(self, reply: str) -> None:
        self._reply = reply
        self.calls: list[tuple[str, str]] = []

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return "mock-title-llm"

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        self.calls.append((system_prompt, user_prompt))
        return self._reply

    async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        yield self._reply


def test_default_meeting_title_format_and_detection() -> None:
    dt = datetime(2026, 12, 9, 18, 30)
    generated = format_default_meeting_title(dt)
    assert generated == "会议 2026-12-09 18:30"
    assert is_default_meeting_title(generated) is True
    assert is_default_meeting_title("") is True
    assert is_default_meeting_title("AI 会议纪要") is True
    assert is_default_meeting_title("会议记录") is True
    assert is_default_meeting_title("腾讯会议纪要") is True
    assert is_default_meeting_title("未命名会议") is True
    assert is_default_meeting_title("周四重点项目上线评审") is False

    assert resolve_start_meeting_title("", dt) == "会议 2026-12-09 18:30"
    assert resolve_start_meeting_title("AI 会议纪要", dt) == "会议 2026-12-09 18:30"
    assert resolve_start_meeting_title("项目架构同步", dt) == "项目架构同步"


def test_sanitize_generated_title_strips_prefixes_and_quotes() -> None:
    assert sanitize_generated_title("会议名称：《订单支付幂等改造评审》\n补充说明") == "订单支付幂等改造评审"
    assert sanitize_generated_title('## "前端双栏工作台 UI 重构方案"。') == "前端双栏工作台 UI 重构方案"
    assert sanitize_generated_title("会议 2026-12-09 18:30") == ""
    assert sanitize_generated_title("   ") == ""
    long_title = "甲" * 60
    assert len(sanitize_generated_title(long_title, max_length=32)) == 32


def test_sample_dialogue_and_prompts_bound_long_transcripts() -> None:
    turns = [
        TranscriptTurn(
            turn_id=f"t_{i}",
            meeting_id="m_long",
            channel=AudioChannel.REMOTE_LOOPBACK,
            speaker_id="s1",
            speaker_name="张工",
            speaker_role="后端",
            text=f"第 {i} 条讨论内容：关于订单状态机和分片超时的细节说明。" * 4,
            start_ms=i * 1000,
            end_ms=i * 1000 + 800,
        )
        for i in range(60)
    ]
    sampled = sample_dialogue_for_title(turns, max_chars=900)
    assert len(sampled) <= 950
    assert "第 0 条讨论内容" in sampled
    assert "第 59 条讨论内容" in sampled

    sys_p, usr_p = build_meeting_title_prompts(turns, summary_markdown="## 1. 概览\n确认风控上线计划")
    assert "仅输出会议名称本身" in sys_p
    assert "确认风控上线计划" in usr_p


@pytest.mark.asyncio
async def test_summarizer_generate_meeting_title_prefers_summary_and_cleans(tmp_path: Path) -> None:
    repo = SqliteStorageRepo(tmp_path / "naming.db")
    repo.initialize()
    try:
        repo.create_meeting(
            MeetingSession(
                meeting_id="m_title_1",
                title="会议 2026-12-09 18:00",
                status=MeetingStatus.ENDED,
                started_at=datetime.now(timezone.utc).isoformat(),
            )
        )
        repo.save_turn(
            TranscriptTurn(
                turn_id="t1",
                meeting_id="m_title_1",
                channel=AudioChannel.LOCAL_MIC,
                speaker_id="local_me",
                speaker_name="我",
                speaker_role="后端",
                text="今天对齐周五发布前的所有重点盯控事项。",
                start_ms=1000,
                end_ms=4000,
            )
        )
        repo.save_summary(
            MeetingSummary(
                meeting_id="m_title_1",
                is_incremental=True,
                content_markdown="### 增量要点\n- 对齐周四重点盯控上线检查项",
                model_used="mock",
                provider_used="openai",
                turn_count_covered=1,
            )
        )

        llm = _TitleMockLLM('主题：「周四重点盯控上线前检查」')
        summarizer = MeetingSummarizer(llm, repo)
        title = await summarizer.generate_meeting_title("m_title_1")

        assert title == "周四重点盯控上线前检查"
        assert len(llm.calls) == 1
        assert "对齐周四重点盯控上线检查项" in llm.calls[0][1]
    finally:
        repo.close()
