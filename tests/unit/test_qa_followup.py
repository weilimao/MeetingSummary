"""Unit tests for multi-turn follow-up Q&A history sanitization, clipping, and streaming."""

from __future__ import annotations

from pathlib import Path
from typing import AsyncIterator
import pytest

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.core.merged_qa import stream_merged_qa
from src.core.qa_history import (
    build_qa_chat_messages,
    build_qa_system_prompt,
    sanitize_qa_history,
    stream_llm_chat,
)
from src.core.summarizer import MeetingSummarizer
from src.shared.models import (
    AudioChannel,
    MeetingSession,
    MeetingStatus,
    MeetingSummary,
    TranscriptTurn,
)


def test_sanitize_qa_history_roles_merging_and_clipping() -> None:
    """Verify role filtering, consecutive merging, dangling turn drop, and round/char caps."""
    raw = [
        {"role": "system", "content": "ignore me"},
        {"role": "assistant", "content": "orphan leading assistant"},
        {"role": "user", "content": "Q1"},
        {"role": "user", "content": "Q1-extra"},
        {"role": "assistant", "content": "A1"},
        {"role": "user", "content": "Q2"},
        {"role": "assistant", "content": "A2"},
        {"role": "user", "content": "Q3-unanswered"},
    ]
    cleaned = sanitize_qa_history(raw, max_rounds=8, max_chars=12000)
    assert cleaned == [
        {"role": "user", "content": "Q1\n\nQ1-extra"},
        {"role": "assistant", "content": "A1"},
        {"role": "user", "content": "Q2"},
        {"role": "assistant", "content": "A2"},
    ]

    # Round limit keeps most recent rounds
    by_rounds = sanitize_qa_history(raw, max_rounds=1, max_chars=12000)
    assert by_rounds == [
        {"role": "user", "content": "Q2"},
        {"role": "assistant", "content": "A2"},
    ]

    # Char limit drops oldest pairs first, and truncates single oversized pair safely
    oversized = [
        {"role": "user", "content": "older-q"},
        {"role": "assistant", "content": "older-a"},
        {"role": "user", "content": "recent-q"},
        {"role": "assistant", "content": "X" * 200},
    ]
    by_chars = sanitize_qa_history(oversized, max_rounds=8, max_chars=80)
    assert len(by_chars) == 2
    assert by_chars[0]["content"] == "recent-q"
    assert len(by_chars[1]["content"]) <= 80 - len("recent-q")
    assert by_chars[1]["content"].endswith("...(已截断)")


def test_build_qa_chat_messages_injects_fresh_context_on_first_turn() -> None:
    """Verify single-turn and multi-turn message assembly with fresh context."""
    single = build_qa_chat_messages("【会议逐字稿】\n发言1", "谁负责后端？", history=[])
    assert single == [
        {"role": "user", "content": "【会议逐字稿】\n发言1\n\n【用户提问】\n谁负责后端？"}
    ]

    followup = build_qa_chat_messages(
        "【会议逐字稿】\n发言1\n发言2",
        "他什么时候交付？",
        history=[
            {"role": "user", "content": "谁负责后端？"},
            {"role": "assistant", "content": "张工负责后端。"},
        ],
    )
    assert len(followup) == 3
    assert followup[0]["role"] == "user"
    assert "发言2" in followup[0]["content"]
    assert "谁负责后端？" in followup[0]["content"]
    assert followup[1] == {"role": "assistant", "content": "张工负责后端。"}
    assert followup[2] == {"role": "user", "content": "【用户追问】\n他什么时候交付？"}
    assert "追问" in build_qa_system_prompt("base", has_history=True)


@pytest.mark.asyncio
async def test_stream_llm_chat_uses_stream_chat_and_fallback() -> None:
    """Verify native stream_chat dispatch vs fallback to stream_complete."""

    class _ChatProvider:
        provider_name = "openai"
        model_name = "mock-chat"

        def __init__(self) -> None:
            self.chat_calls: list[tuple[str, list[dict[str, str]]]] = []

        async def complete(self, system_prompt: str, user_prompt: str) -> str:
            return "ok"

        async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
            yield "single"

        async def stream_chat(
            self, system_prompt: str, messages: list[dict[str, str]]
        ) -> AsyncIterator[str]:
            self.chat_calls.append((system_prompt, messages))
            yield "chat-ok"

    class _LegacyProvider:
        provider_name = "openai"
        model_name = "mock-legacy"

        def __init__(self) -> None:
            self.prompts: list[str] = []

        async def complete(self, system_prompt: str, user_prompt: str) -> str:
            return "ok"

        async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
            self.prompts.append(user_prompt)
            yield "fallback-ok"

    msgs = [
        {"role": "user", "content": "ctx\nQ1"},
        {"role": "assistant", "content": "A1"},
        {"role": "user", "content": "【用户追问】\nQ2"},
    ]

    chat_llm = _ChatProvider()
    out_chat = [c async for c in stream_llm_chat(chat_llm, "sys", msgs)]
    assert "".join(out_chat) == "chat-ok"
    assert len(chat_llm.chat_calls) == 1
    assert chat_llm.chat_calls[0][1] == msgs

    legacy_llm = _LegacyProvider()
    out_legacy = [c async for c in stream_llm_chat(legacy_llm, "sys", msgs)]
    assert "".join(out_legacy) == "fallback-ok"
    assert "A1" in legacy_llm.prompts[0]
    assert "Q2" in legacy_llm.prompts[0]


@pytest.mark.asyncio
async def test_summarizer_and_merged_qa_followup_with_live_context(tmp_path: Path) -> None:
    """Verify follow-up Q&A injects latest meeting turns/summaries and preserves history."""

    class _RecordingChatLLM:
        provider_name = "openai"
        model_name = "mock-qa"

        def __init__(self) -> None:
            self.recorded_chats: list[list[dict[str, str]]] = []

        async def complete(self, system_prompt: str, user_prompt: str) -> str:
            return "ok"

        async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
            yield "single-ok"

        async def stream_chat(
            self, system_prompt: str, messages: list[dict[str, str]]
        ) -> AsyncIterator[str]:
            self.recorded_chats.append(messages)
            yield "followup-ok"

    repo = SqliteStorageRepo(tmp_path / "qa_followup.db")
    repo.initialize()
    try:
        repo.create_meeting(
            MeetingSession("m1", "产品评审会", MeetingStatus.RUNNING, "2026-12-10T09:00:00Z")
        )
        repo.save_turn(
            TranscriptTurn(
                "t1", "m1", AudioChannel.REMOTE_LOOPBACK, "r1", "王总", "PM", "先上线核心问答。", 0, 1000
            )
        )
        repo.save_summary(MeetingSummary("m1", False, "## 结论\n先上线核心问答。", "mock", "openai", 1))
        repo.create_meeting(
            MeetingSession("m2", "技术方案会", MeetingStatus.ENDED, "2026-12-10T10:00:00Z")
        )
        repo.save_summary(MeetingSummary("m2", False, "## 结论\n周四完成测试。", "mock", "openai", 1))

        # Add a newer turn before the follow-up question
        repo.save_turn(
            TranscriptTurn(
                "t2", "m1", AudioChannel.LOCAL_MIC, "l1", "我", "前端", "周五补齐多轮追问。", 1000, 2000
            )
        )

        llm = _RecordingChatLLM()
        summarizer = MeetingSummarizer(llm=llm, repo=repo)

        chunks_single = [
            d
            async for d in summarizer.stream_qa(
                "m1",
                "第一轮先做什么？",
                source_kind="turns",
                history=[
                    {"role": "user", "content": "会议主题是什么？"},
                    {"role": "assistant", "content": "讨论上线排期。"},
                ],
            )
        ]
        assert "".join(chunks_single) == "followup-ok"
        sent_single = llm.recorded_chats[-1]
        assert "周五补齐多轮追问" in sent_single[0]["content"]
        assert sent_single[1] == {"role": "assistant", "content": "讨论上线排期。"}
        assert "第一轮先做什么？" in sent_single[2]["content"]

        chunks_merged = [
            d
            async for d in stream_merged_qa(
                llm=llm,
                repo=repo,
                meeting_ids=["m1", "m2"],
                question="哪天完成测试？",
                history=[
                    {"role": "user", "content": "两场会各自结论是什么？"},
                    {"role": "assistant", "content": "产品会定核心问答，技术会定测试时间。"},
                ],
            )
        ]
        assert "".join(chunks_merged) == "followup-ok"
        sent_merged = llm.recorded_chats[-1]
        assert "产品评审会" in sent_merged[0]["content"]
        assert "技术方案会" in sent_merged[0]["content"]
        assert sent_merged[1]["content"] == "产品会定核心问答，技术会定测试时间。"
        assert "哪天完成测试？" in sent_merged[2]["content"]
    finally:
        repo.close()
