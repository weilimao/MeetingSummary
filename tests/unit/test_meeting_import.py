"""Unit tests for meeting archive import parser and repository roundtrip."""

from __future__ import annotations

from pathlib import Path
import pytest

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.core.meeting_exporter import build_meeting_markdown
from src.core.meeting_importer import import_meeting_from_text
from src.shared.models import (
    AudioChannel,
    MeetingSession,
    MeetingStatus,
    MeetingSummary,
    TranscriptTurn,
)


def test_import_roundtrip_preserves_summaries_turns_and_cursor(tmp_path: Path) -> None:
    session = MeetingSession(
        meeting_id="mtg_origin_1",
        title="轨交二期联调评审",
        status=MeetingStatus.ENDED,
        started_at="2026-12-08T08:00:00+00:00",
        ended_at="2026-12-08T09:00:00+00:00",
    )
    turns = [
        TranscriptTurn(
            turn_id="t1",
            meeting_id="mtg_origin_1",
            channel=AudioChannel.REMOTE_LOOPBACK,
            speaker_id="rem_1",
            speaker_name="张工",
            speaker_role="后端",
            text="机械类告警需要绘制图像。\n第二行补充说明。",
            start_ms=12_000,
            end_ms=15_000,
        ),
        TranscriptTurn(
            turn_id="t2",
            meeting_id="mtg_origin_1",
            channel=AudioChannel.LOCAL_MIC,
            speaker_id="local_me",
            speaker_name="本地发言人 1",
            speaker_role="本地参会人",
            text="收到，前端本周接入。",
            start_ms=25_000,
            end_ms=28_000,
        ),
    ]
    summaries = [
        MeetingSummary(
            meeting_id="mtg_origin_1",
            is_incremental=False,
            content_markdown="## 1. 会议概览\n确认机械类告警绘图方案。\n\n## 2. 待办\n- 前端接入",
            model_used="deepseek-v4",
            provider_used="openai",
            turn_count_covered=2,
            created_at="2026-12-08T09:01:00+00:00",
        ),
        MeetingSummary(
            meeting_id="mtg_origin_1",
            is_incremental=True,
            content_markdown="### 增量时段\n讨论了告警图像。",
            model_used="deepseek-v4",
            provider_used="openai",
            turn_count_covered=1,
            created_at="2026-12-08T08:30:00+00:00",
        ),
    ]
    exported_md = build_meeting_markdown(session, turns, summaries)

    repo = SqliteStorageRepo(tmp_path / "import_dest.db")
    repo.initialize()
    try:
        export_dir = tmp_path / "exports"
        res = import_meeting_from_text(
            repo=repo,
            filename="20261208_轨交二期联调评审_mtg_origin_1.md",
            content=exported_md,
            export_dir=export_dir,
        )
        assert res.meeting.meeting_id != "mtg_origin_1"
        assert res.meeting.title == "轨交二期联调评审"
        assert res.turn_count == 2
        assert res.has_final_summary is True
        assert res.has_incremental_summary is True
        assert res.archive_path is not None and Path(res.archive_path).is_file()

        loaded_turns = repo.list_turns(res.meeting.meeting_id)
        assert len(loaded_turns) == 2
        assert loaded_turns[0].channel == AudioChannel.REMOTE_LOOPBACK
        assert loaded_turns[0].speaker_name == "张工"
        assert loaded_turns[0].speaker_role == "后端"
        assert "第二行补充说明" in loaded_turns[0].text
        assert loaded_turns[1].channel == AudioChannel.LOCAL_MIC

        latest_inc, covered_ids = repo.get_latest_incremental_state(res.meeting.meeting_id)
        assert latest_inc is not None
        assert len(covered_ids) == 1
        assert covered_ids[0] == loaded_turns[0].turn_id
    finally:
        repo.close()


def test_import_generic_markdown_and_rejects_empty(tmp_path: Path) -> None:
    repo = SqliteStorageRepo(tmp_path / "generic.db")
    repo.initialize()
    try:
        res = import_meeting_from_text(
            repo=repo,
            filename="外部纪要.md",
            content="# 外部架构评审\n\n确认了数据库分表方案与压测排期。",
        )
        assert res.meeting.title == "外部架构评审"
        assert res.has_final_summary is True
        assert res.turn_count == 0

        with pytest.raises(ValueError):
            import_meeting_from_text(repo=repo, filename="empty.md", content="   \n ")
    finally:
        repo.close()
