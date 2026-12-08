"""Unit tests for sectioned multi-pass meeting summarizer and detail-level controls."""

from __future__ import annotations

from pathlib import Path
from typing import AsyncIterator

import pytest

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.core.incremental_summarizer import IncrementalPromptConfig
from src.core.summarizer import MeetingSummarizer
from src.core.summary_sections import DETAIL_PROFILES, split_dialogue_chunks
from src.shared.models import AudioChannel, MeetingSession, MeetingStatus, MeetingSummary, TranscriptTurn


class _RecordingLLM:
    def __init__(self) -> None:
        self.complete_calls: list[tuple[str, str]] = []
        self.stream_calls: list[tuple[str, str]] = []

    @property
    def provider_name(self) -> str:
        return "openai"

    @property
    def model_name(self) -> str:
        return "mock-section-llm"

    def _route_reply(self, system_prompt: str, user_prompt: str) -> str:
        if "本时段新增会议对话" in user_prompt:
            return "- **新增核心议题与结论**：本时段确认了新接口字段校验规则。\n- **分角色新增观点**：张工(后端)补充边界处理。"
        if "时段分片" in user_prompt:
            return "- 时段要点：讨论订单状态机与风控校验规则 [00:01:00]"
        if "第 1 章" in system_prompt:
            # Simulate LLM repeating the heading so deduplication is exercised.
            return "## 1. 会议概览与议题脉络\n- **会议主题**：需求澄清会\n- **核心结论**：确认幂等键规则"
        if "议题深度拆解" in system_prompt:
            return "### 订单状态机\n- 明确待支付到已关闭超时时间为 30 分钟。"
        if "第 3 章" in system_prompt:
            return "- **张工(后端)**：提出接口幂等校验方案。\n- **李产品(PM)**：确认 30 分钟超时。"
        return "### 4.1 可执行待办任务清单（Action Items）\n| 1 | 补充幂等字段 | ... |\n### 4.2 待澄清问题与风险遗留（Open Questions & Risks）\n- 无"

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        self.complete_calls.append((system_prompt, user_prompt))
        return self._route_reply(system_prompt, user_prompt)

    async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        self.stream_calls.append((system_prompt, user_prompt))
        text = self._route_reply(system_prompt, user_prompt)
        mid = max(1, len(text) // 2)
        yield text[:mid]
        yield text[mid:]


def _seed_meeting(repo: SqliteStorageRepo, meeting_id: str, turns: list[TranscriptTurn]) -> None:
    repo.create_meeting(
        MeetingSession(
            meeting_id=meeting_id,
            title="需求澄清测试会议",
            status=MeetingStatus.ENDED,
            started_at="2026-12-07T08:00:00+00:00",
        )
    )
    for turn in turns:
        repo.save_turn(turn)


@pytest.mark.asyncio
async def test_sectioned_final_summary_runs_four_passes_and_persists(tmp_path: Path) -> None:
    repo = SqliteStorageRepo(tmp_path / "sum.db")
    repo.initialize()
    try:
        turns = [
            TranscriptTurn(
                turn_id="t1",
                meeting_id="m1",
                channel=AudioChannel.REMOTE_LOOPBACK,
                speaker_id="s1",
                speaker_name="张工",
                speaker_role="后端",
                text="订单支付回调必须做幂等键校验，超时时间设为 30 分钟。",
                start_ms=10_000,
                end_ms=15_000,
            ),
            TranscriptTurn(
                turn_id="t2",
                meeting_id="m1",
                channel=AudioChannel.LOCAL_MIC,
                speaker_id="s2",
                speaker_name="李产品",
                speaker_role="PM",
                text="同意 30 分钟，且退款单号需要单独记录来源渠道。",
                start_ms=20_000,
                end_ms=26_000,
            ),
        ]
        _seed_meeting(repo, "m1", turns)
        llm = _RecordingLLM()
        summarizer = MeetingSummarizer(llm, repo, default_detail_level="detailed")

        summary = await summarizer.generate_final("m1")
        assert len(llm.complete_calls) == 4
        # Ensure duplicate leading heading was stripped cleanly.
        assert summary.content_markdown.count("## 1. 会议概览与议题脉络") == 1
        assert "## 2. 议题深度拆解与需求细节" in summary.content_markdown
        assert "## 3. 各发言人核心观点与诉求明细" in summary.content_markdown
        assert "## 4. 待办任务、风险与待确认清单" in summary.content_markdown
        # Roster must inject both speakers into Pass 3 prompt.
        assert "张工(后端)" in llm.complete_calls[2][1]
        assert "李产品(PM)" in llm.complete_calls[2][1]

        saved = repo.list_summaries("m1")
        assert len(saved) == 1
        assert saved[0].turn_count_covered == 2
    finally:
        repo.close()


@pytest.mark.asyncio
async def test_long_meeting_exhaustive_splits_chunks_and_streams_sections(tmp_path: Path) -> None:
    repo = SqliteStorageRepo(tmp_path / "long_sum.db")
    repo.initialize()
    try:
        # Generate > 7000 chars to exceed 'exhaustive' threshold (6000) and chunk_size (4500).
        turns: list[TranscriptTurn] = []
        speakers = [("s1", "王经理", "产品"), ("s2", "赵工", "前端"), ("s3", "刘工", "后端"), ("s4", "陈测", "QA")]
        for i in range(80):
            sid, name, role = speakers[i % len(speakers)]
            turns.append(
                TranscriptTurn(
                    turn_id=f"lt_{i}",
                    meeting_id="m_long",
                    channel=AudioChannel.REMOTE_LOOPBACK,
                    speaker_id=sid,
                    speaker_name=name,
                    speaker_role=role,
                    text=(
                        f"第 {i + 1} 条澄清细节：订单状态流转与风控拦截码 E{100 + i} 必须在接口返回中保留完整字段，"
                        "并且前端需要展示对应错误原因提示及重试按钮状态。"
                    ),
                    start_ms=i * 30_000,
                    end_ms=i * 30_000 + 8_000,
                )
            )
        _seed_meeting(repo, "m_long", turns)

        chunks = split_dialogue_chunks(turns, DETAIL_PROFILES["exhaustive"]["chunk_size"])
        assert len(chunks) >= 2

        llm = _RecordingLLM()
        summarizer = MeetingSummarizer(llm, repo, default_detail_level="detailed")
        events = [
            evt async for evt in summarizer.stream_final_sections("m_long", detail_level="exhaustive")
        ]

        statuses = [e for e in events if e["event"] == "status"]
        starts = [e for e in events if e["event"] == "section_start"]
        deltas = "".join(e["delta"] for e in events if e["event"] == "delta")
        done_evts = [e for e in events if e["event"] == "done"]

        assert len(statuses) == len(chunks)
        assert len(llm.complete_calls) == len(chunks)
        # Stream sections: Overview + N topic sub-sections + Speakers + Actions
        assert len(starts) == 3 + len(chunks)
        assert len(done_evts) == 1
        assert "## 2. 议题深度拆解与需求细节" in deltas
        assert "### 2.1 时段 1" in deltas
        assert f"### 2.{len(chunks)} 时段 {len(chunks)}" in deltas
        assert done_evts[0]["summary"]["turn_count_covered"] == 80
        assert len(repo.list_summaries("m_long")) == 1
    finally:
        repo.close()


@pytest.mark.asyncio
async def test_incremental_delta_only_new_turns_bounded_context_and_noop_shortcircuit(
    tmp_path: Path,
) -> None:
    repo = SqliteStorageRepo(tmp_path / "inc_delta.db")
    repo.initialize()
    try:
        initial_turns = [
            TranscriptTurn(
                turn_id=f"t_{i}",
                meeting_id="m_inc",
                channel=AudioChannel.REMOTE_LOOPBACK,
                speaker_id="s1" if i % 2 == 0 else "s2",
                speaker_name="张工" if i % 2 == 0 else "李产品",
                speaker_role="后端" if i % 2 == 0 else "PM",
                text=f"第 {i} 条历史讨论内容：明确基础校验规则 R{i}。",
                start_ms=i * 10_000,
                end_ms=i * 10_000 + 5_000,
            )
            for i in range(1, 7)
        ]
        _seed_meeting(repo, "m_inc", initial_turns)

        llm = _RecordingLLM()
        summarizer = MeetingSummarizer(
            llm,
            repo,
            incremental_config=IncrementalPromptConfig(
                overlap_turns=2,
                context_max_chars=260,
                max_batch_turns=20,
                max_batch_chars=8000,
            ),
        )

        # Round 1: initial 6 turns
        sum1 = await summarizer.generate_incremental("m_inc")
        assert len(llm.complete_calls) == 1
        assert sum1.turn_count_covered == 6
        assert "### 增量时段" in sum1.content_markdown
        assert "新增 6 条，累计覆盖 6 条" in sum1.content_markdown

        # Calling again with no new turns must skip LLM completely (0 tokens)
        sum_noop = await summarizer.generate_incremental("m_inc")
        assert len(llm.complete_calls) == 1
        assert sum_noop.content_markdown == sum1.content_markdown

        # Round 2: add 2 newer turns + 1 late out-of-order turn earlier than t_6
        new_turns = [
            TranscriptTurn(
                turn_id="t_late",
                meeting_id="m_inc",
                channel=AudioChannel.LOCAL_MIC,
                speaker_id="s2",
                speaker_name="李产品",
                speaker_role="PM",
                text="补充一条稍早时段的长发言：审批流必须保留驳回原因。",
                start_ms=55_000,
                end_ms=59_000,
            ),
            TranscriptTurn(
                turn_id="t_7",
                meeting_id="m_inc",
                channel=AudioChannel.REMOTE_LOOPBACK,
                speaker_id="s1",
                speaker_name="张工",
                speaker_role="后端",
                text="第 7 条新发言：收到，驳回原因字段长度限制为 500 字。",
                start_ms=70_000,
                end_ms=74_000,
            ),
            TranscriptTurn(
                turn_id="t_8",
                meeting_id="m_inc",
                channel=AudioChannel.LOCAL_MIC,
                speaker_id="s2",
                speaker_name="李产品",
                speaker_role="PM",
                text="第 8 条新发言：同意 500 字上限，今天下班前更新原型。",
                start_ms=80_000,
                end_ms=84_000,
            ),
        ]
        for t in new_turns:
            repo.save_turn(t)

        sum2 = await summarizer.generate_incremental("m_inc")
        assert len(llm.complete_calls) == 2
        assert sum2.turn_count_covered == 9

        _, usr_prompt = llm.complete_calls[1]
        main_section = usr_prompt.split("【本时段新增会议对话")[1]
        # Primary section contains ONLY the 3 newly arrived turns (including late out-of-order turn).
        assert "t_late" not in main_section  # turn_id isn't printed, check text:
        assert "审批流必须保留驳回原因" in main_section
        assert "第 7 条新发言" in main_section
        assert "第 8 条新发言" in main_section
        assert "第 1 条历史讨论内容" not in usr_prompt
        assert "第 2 条历史讨论内容" not in usr_prompt
        # Overlap window includes bounded preceding turns only as bridge context
        assert "【紧邻前序衔接发言" in usr_prompt
        overlap_section = usr_prompt.split("【紧邻前序衔接发言")[1].split("【本时段新增会议对话")[0]
        assert "第 5 条历史讨论内容" in overlap_section
        assert "第 4 条历史讨论内容" in overlap_section
        assert "第 3 条历史讨论内容" not in overlap_section

        # Previous summary context stays bounded within context_max_chars (260 + header)
        prev_section = usr_prompt.split("【前序已生成纪要")[1].split("【紧邻前序衔接发言")[0]
        assert len(prev_section) <= 320

        # Final markdown preserves Round 1 block and appends Round 2 block
        assert "新增 6 条，累计覆盖 6 条" in sum2.content_markdown
        assert "新增 3 条，累计覆盖 9 条" in sum2.content_markdown
        assert "\n\n---\n\n" in sum2.content_markdown
    finally:
        repo.close()


@pytest.mark.asyncio
async def test_incremental_legacy_summary_fallback_and_batching(tmp_path: Path) -> None:
    repo = SqliteStorageRepo(tmp_path / "inc_legacy.db")
    repo.initialize()
    try:
        turns = [
            TranscriptTurn(
                turn_id=f"lt_{i}",
                meeting_id="m_legacy",
                channel=AudioChannel.LOCAL_MIC,
                speaker_id="s1",
                speaker_name="王经理",
                speaker_role="产品",
                text=f"第 {i} 条澄清规则细节内容。",
                start_ms=i * 10_000,
                end_ms=i * 10_000 + 3_000,
            )
            for i in range(1, 8)
        ]
        _seed_meeting(repo, "m_legacy", turns)
        # Seed a legacy incremental summary without covered_turn_ids metadata
        repo.save_summary(
            MeetingSummary(
                meeting_id="m_legacy",
                is_incremental=True,
                content_markdown="## 旧版实时纪要\n- 已总结前 3 条。",
                model_used="legacy-model",
                provider_used="openai",
                turn_count_covered=3,
            )
        )

        llm = _RecordingLLM()
        summarizer = MeetingSummarizer(
            llm,
            repo,
            incremental_config=IncrementalPromptConfig(
                overlap_turns=2,
                context_max_chars=1000,
                max_batch_turns=2,
                max_batch_chars=8000,
            ),
        )
        res = await summarizer.generate_incremental("m_legacy")
        # Remaining 4 turns (lt_4..lt_7) split into 2 batches of 2 turns each
        assert len(llm.complete_calls) == 2
        assert res.turn_count_covered == 7
        assert res.content_markdown.startswith("## 旧版实时纪要")
        assert "新增 2 条，累计覆盖 5 条" in res.content_markdown
        assert "新增 2 条，累计覆盖 7 条" in res.content_markdown
        assert "第 1 条澄清规则" not in llm.complete_calls[0][1]
        assert "第 4 条澄清规则" in llm.complete_calls[0][1]
        assert "第 6 条澄清规则" in llm.complete_calls[1][1]
    finally:
        repo.close()
