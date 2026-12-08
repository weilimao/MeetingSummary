"""Integration tests for SQLite persistence and binary voiceprint round-trips."""

from __future__ import annotations

from pathlib import Path
import numpy as np

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.shared.models import (
    AudioChannel,
    MeetingSession,
    MeetingStatus,
    MeetingSummary,
    SpeakerProfile,
    TranscriptTurn,
)


def test_speaker_and_meeting_crud(tmp_path: Path) -> None:
    """Verify full CRUD lifecycle across meetings, turns, summaries, and voiceprints."""
    db_file = tmp_path / "integration_repo.db"
    repo = SqliteStorageRepo(db_file)
    repo.initialize()
    try:
        session = MeetingSession(
            meeting_id="mtg_repo_1",
            title="架构评审会",
            status=MeetingStatus.RUNNING,
            started_at="2026-12-07T10:00:00Z",
        )
        repo.create_meeting(session)
        assert repo.update_meeting_title("mtg_repo_1", "架构评审会(终稿)") is True
        fetched = repo.get_meeting("mtg_repo_1")
        assert fetched is not None
        assert fetched.title == "架构评审会(终稿)"

        repo.save_turn(
            TranscriptTurn(
                turn_id="turn_1",
                meeting_id="mtg_repo_1",
                channel=AudioChannel.LOCAL_MIC,
                speaker_id="local_me",
                speaker_name="我",
                speaker_role="主讲人",
                text="今天讨论声纹分离方案。",
                start_ms=0,
                end_ms=2500,
            )
        )
        turns = repo.list_turns("mtg_repo_1")
        assert len(turns) == 1
        assert turns[0].speaker_role == "主讲人"

        repo.save_summary(
            MeetingSummary(
                meeting_id="mtg_repo_1",
                is_incremental=True,
                content_markdown="## 实时增量摘要\n先记录一条。",
                model_used="gpt-4o-mini",
                provider_used="openai",
                turn_count_covered=1,
            )
        )
        repo.save_summary(
            MeetingSummary(
                meeting_id="mtg_repo_1",
                is_incremental=False,
                content_markdown="## 会议概览\n确认声纹方案。",
                model_used="gpt-4o-mini",
                provider_used="openai",
                turn_count_covered=1,
            )
        )
        summaries = repo.list_summaries("mtg_repo_1")
        assert len(summaries) == 2
        assert "确认声纹方案" in summaries[0].content_markdown
        stats = repo.get_meeting_stats(["mtg_repo_1"])
        assert stats["mtg_repo_1"] == {
            "turn_count": 1,
            "incremental_summary_count": 1,
            "final_summary_count": 1,
        }

        emb = np.linspace(0.1, 1.0, 192, dtype=np.float32)
        repo.upsert_voiceprint(
            SpeakerProfile(
                speaker_id="vp_test",
                display_name="王工",
                role="测试工程师",
                is_registered=True,
                embedding=emb,
                sample_count=2,
            )
        )
        vps = repo.list_voiceprints()
        assert len(vps) == 1
        assert np.allclose(vps[0].embedding, emb)
        assert repo.delete_voiceprint("vp_test") is True
        assert repo.list_voiceprints() == []

        healed = repo.close_stale_running_meetings("2026-12-07T12:00:00Z")
        assert len(healed) == 1
        assert healed[0].meeting_id == "mtg_repo_1"
        assert healed[0].status == MeetingStatus.ENDED
        assert repo.get_meeting("mtg_repo_1").status == MeetingStatus.ENDED  # type: ignore[union-attr]
        assert repo.close_stale_running_meetings("2026-12-07T12:01:00Z") == []

        # Deleting a meeting cascades to turns and summaries
        assert repo.delete_meeting("mtg_repo_1") is True
        assert repo.get_meeting("mtg_repo_1") is None
        assert repo.list_turns("mtg_repo_1") == []
        assert repo.list_summaries("mtg_repo_1") == []
        assert repo.delete_meeting("nonexistent_id") is False
    finally:
        repo.close()


def test_legacy_db_migration_and_incremental_cursor_roundtrip(tmp_path: Path) -> None:
    """Verify legacy DBs without covered_turn_ids_json migrate cleanly and persist cursors."""
    import sqlite3

    db_file = tmp_path / "legacy_repo.db"
    conn = sqlite3.connect(str(db_file))
    conn.executescript(
        """
        CREATE TABLE meetings (
            meeting_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            status TEXT NOT NULL,
            started_at TEXT NOT NULL,
            ended_at TEXT,
            external_meeting_code TEXT
        );
        CREATE TABLE transcript_turns (
            turn_id TEXT PRIMARY KEY,
            meeting_id TEXT NOT NULL,
            channel TEXT NOT NULL,
            speaker_id TEXT NOT NULL,
            speaker_name TEXT NOT NULL,
            speaker_role TEXT NOT NULL DEFAULT '',
            text TEXT NOT NULL,
            start_ms INTEGER NOT NULL,
            end_ms INTEGER NOT NULL,
            confidence REAL NOT NULL DEFAULT 1.0,
            created_at TEXT NOT NULL
        );
        CREATE TABLE meeting_summaries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            meeting_id TEXT NOT NULL,
            is_incremental INTEGER NOT NULL,
            content_markdown TEXT NOT NULL,
            model_used TEXT NOT NULL,
            provider_used TEXT NOT NULL,
            turn_count_covered INTEGER NOT NULL,
            created_at TEXT NOT NULL
        );
        INSERT INTO meetings VALUES ('m_old', '旧版会议', 'ended', '2026-12-01T10:00:00Z', '2026-12-01T11:00:00Z', NULL);
        INSERT INTO meeting_summaries (meeting_id, is_incremental, content_markdown, model_used, provider_used, turn_count_covered, created_at)
        VALUES ('m_old', 1, '旧版增量内容', 'gpt-4o-mini', 'openai', 2, '2026-12-01T10:30:00Z');
        """
    )
    conn.commit()
    conn.close()

    repo = SqliteStorageRepo(db_file)
    repo.initialize()
    try:
        latest_old, cursor_old = repo.get_latest_incremental_state("m_old")
        assert latest_old is not None
        assert latest_old.turn_count_covered == 2
        assert cursor_old == []

        repo.save_summary(
            MeetingSummary(
                meeting_id="m_old",
                is_incremental=True,
                content_markdown="旧版增量内容\n\n---\n\n### 增量时段",
                model_used="gpt-4o-mini",
                provider_used="openai",
                turn_count_covered=3,
            ),
            covered_turn_ids=["t1", "t2", "t3"],
        )
        latest_new, cursor_new = repo.get_latest_incremental_state("m_old")
        assert latest_new is not None
        assert latest_new.turn_count_covered == 3
        assert cursor_new == ["t1", "t2", "t3"]
    finally:
        repo.close()
