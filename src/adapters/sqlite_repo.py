"""SQLite persistence repository for meetings, attributed transcripts, summaries, and voiceprints."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
import threading
from typing import Optional
import numpy as np

from src.shared.models import (
    AudioChannel,
    MeetingSession,
    MeetingStatus,
    MeetingSummary,
    SpeakerProfile,
    TranscriptTurn,
)


class SqliteStorageRepo:
    """Thread-safe SQLite repository with WAL mode and explicit lifecycle management."""

    def __init__(self, db_path: str | Path) -> None:
        self._db_path = Path(db_path)
        self._lock = threading.Lock()
        self._conn: Optional[sqlite3.Connection] = None

    def initialize(self) -> None:
        """Create database file, parent directories, and schema tables if missing."""
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock:
            self._conn = sqlite3.connect(str(self._db_path), check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS meetings (
                    meeting_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    status TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    ended_at TEXT,
                    external_meeting_code TEXT
                );

                CREATE TABLE IF NOT EXISTS transcript_turns (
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
                    created_at TEXT NOT NULL,
                    audio_rel_path TEXT NOT NULL DEFAULT '',
                    FOREIGN KEY (meeting_id) REFERENCES meetings(meeting_id) ON DELETE CASCADE
                );

                CREATE INDEX IF NOT EXISTS idx_turns_meeting_time
                    ON transcript_turns (meeting_id, start_ms);

                CREATE TABLE IF NOT EXISTS meeting_summaries (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    meeting_id TEXT NOT NULL,
                    is_incremental INTEGER NOT NULL,
                    content_markdown TEXT NOT NULL,
                    model_used TEXT NOT NULL,
                    provider_used TEXT NOT NULL,
                    turn_count_covered INTEGER NOT NULL,
                    covered_turn_ids_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (meeting_id) REFERENCES meetings(meeting_id) ON DELETE CASCADE
                );

                CREATE TABLE IF NOT EXISTS speaker_voiceprints (
                    speaker_id TEXT PRIMARY KEY,
                    display_name TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT '',
                    embedding_blob BLOB NOT NULL,
                    embedding_dim INTEGER NOT NULL,
                    sample_count INTEGER NOT NULL DEFAULT 1,
                    updated_at TEXT NOT NULL
                );
                """
            )
            self._ensure_summary_cursor_column(self._conn)
            self._ensure_turn_audio_column(self._conn)
            self._conn.commit()

    @staticmethod
    def _ensure_turn_audio_column(conn: sqlite3.Connection) -> None:
        """Add audio_rel_path column to legacy databases without losing existing transcript turns."""
        cols = {
            str(row["name"])
            for row in conn.execute("PRAGMA table_info(transcript_turns)").fetchall()
        }
        if "audio_rel_path" not in cols:
            conn.execute(
                "ALTER TABLE transcript_turns ADD COLUMN audio_rel_path TEXT NOT NULL DEFAULT ''"
            )

    @staticmethod
    def _ensure_summary_cursor_column(conn: sqlite3.Connection) -> None:
        """Add covered_turn_ids_json column to legacy databases without losing existing rows."""
        cols = {
            str(row["name"])
            for row in conn.execute("PRAGMA table_info(meeting_summaries)").fetchall()
        }
        if "covered_turn_ids_json" not in cols:
            conn.execute(
                "ALTER TABLE meeting_summaries ADD COLUMN covered_turn_ids_json TEXT NOT NULL DEFAULT '[]'"
            )

    def _require_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            raise RuntimeError("SqliteStorageRepo.initialize() must be called before use.")
        return self._conn

    def create_meeting(self, session: MeetingSession) -> None:
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO meetings (meeting_id, title, status, started_at, ended_at, external_meeting_code)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    session.meeting_id,
                    session.title,
                    session.status.value,
                    session.started_at,
                    session.ended_at,
                    session.external_meeting_code,
                ),
            )
            conn.commit()

    def update_meeting_status(
        self,
        meeting_id: str,
        status: str,
        ended_at: Optional[str] = None,
    ) -> None:
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                "UPDATE meetings SET status = ?, ended_at = COALESCE(?, ended_at) WHERE meeting_id = ?",
                (status, ended_at, meeting_id),
            )
            conn.commit()

    def update_meeting_title(self, meeting_id: str, title: str) -> bool:
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute(
                "UPDATE meetings SET title = ? WHERE meeting_id = ?",
                (title, meeting_id),
            )
            conn.commit()
            return cur.rowcount > 0

    def delete_meeting(self, meeting_id: str) -> bool:
        """Delete a meeting row; foreign key CASCADE removes child turns and summaries."""
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute(
                "DELETE FROM meetings WHERE meeting_id = ?",
                (meeting_id,),
            )
            conn.commit()
            return cur.rowcount > 0

    def close_stale_running_meetings(self, ended_at: str) -> list[MeetingSession]:
        """Finalize any leftover running/stopping meetings from an interrupted process."""
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                "SELECT * FROM meetings WHERE status IN (?, ?)",
                (MeetingStatus.RUNNING.value, MeetingStatus.STOPPING.value),
            ).fetchall()
            if not rows:
                return []
            conn.execute(
                """
                UPDATE meetings
                SET status = ?, ended_at = COALESCE(ended_at, ?)
                WHERE status IN (?, ?)
                """,
                (
                    MeetingStatus.ENDED.value,
                    ended_at,
                    MeetingStatus.RUNNING.value,
                    MeetingStatus.STOPPING.value,
                ),
            )
            conn.commit()
            healed: list[MeetingSession] = []
            for row in rows:
                session = self._row_to_meeting(row)
                session.status = MeetingStatus.ENDED
                if not session.ended_at:
                    session.ended_at = ended_at
                healed.append(session)
            return healed

    def get_meeting(self, meeting_id: str) -> Optional[MeetingSession]:
        with self._lock:
            conn = self._require_conn()
            row = conn.execute(
                "SELECT * FROM meetings WHERE meeting_id = ?", (meeting_id,)
            ).fetchone()
            return self._row_to_meeting(row) if row else None

    def list_meetings(self, limit: int = 50) -> list[MeetingSession]:
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                "SELECT * FROM meetings ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
            return [self._row_to_meeting(r) for r in rows]

    def get_meeting_stats(self, meeting_ids: list[str]) -> dict[str, dict[str, int]]:
        stats: dict[str, dict[str, int]] = {
            mid: {
                "turn_count": 0,
                "incremental_summary_count": 0,
                "final_summary_count": 0,
            }
            for mid in meeting_ids
        }
        if not meeting_ids:
            return stats
        placeholders = ",".join("?" for _ in meeting_ids)
        with self._lock:
            conn = self._require_conn()
            turn_rows = conn.execute(
                f"SELECT meeting_id, COUNT(*) AS cnt FROM transcript_turns "
                f"WHERE meeting_id IN ({placeholders}) GROUP BY meeting_id",
                tuple(meeting_ids),
            ).fetchall()
            for r in turn_rows:
                mid = str(r["meeting_id"])
                if mid in stats:
                    stats[mid]["turn_count"] = int(r["cnt"])

            sum_rows = conn.execute(
                f"SELECT meeting_id, is_incremental, COUNT(*) AS cnt FROM meeting_summaries "
                f"WHERE meeting_id IN ({placeholders}) GROUP BY meeting_id, is_incremental",
                tuple(meeting_ids),
            ).fetchall()
            for r in sum_rows:
                mid = str(r["meeting_id"])
                if mid in stats:
                    key = (
                        "incremental_summary_count"
                        if bool(r["is_incremental"])
                        else "final_summary_count"
                    )
                    stats[mid][key] = int(r["cnt"])
        return stats

    def save_turn(self, turn: TranscriptTurn) -> None:
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO transcript_turns (
                    turn_id, meeting_id, channel, speaker_id, speaker_name,
                    speaker_role, text, start_ms, end_ms, confidence, created_at,
                    audio_rel_path
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    turn.turn_id,
                    turn.meeting_id,
                    turn.channel.value,
                    turn.speaker_id,
                    turn.speaker_name,
                    turn.speaker_role,
                    turn.text,
                    turn.start_ms,
                    turn.end_ms,
                    turn.confidence,
                    turn.created_at,
                    turn.audio_rel_path,
                ),
            )
            conn.commit()

    def list_turns(self, meeting_id: str) -> list[TranscriptTurn]:
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                "SELECT * FROM transcript_turns WHERE meeting_id = ? ORDER BY start_ms ASC, created_at ASC",
                (meeting_id,),
            ).fetchall()
            return [self._row_to_turn(r) for r in rows]

    def get_turn_audio_path(self, meeting_id: str, turn_id: str) -> Optional[str]:
        """Return stored relative audio path for a turn, or None when turn does not exist."""
        with self._lock:
            conn = self._require_conn()
            row = conn.execute(
                "SELECT audio_rel_path FROM transcript_turns WHERE meeting_id = ? AND turn_id = ?",
                (meeting_id, turn_id),
            ).fetchone()
            if row is None:
                return None
            return str(row["audio_rel_path"] or "")

    def clear_turn_audio_by_rel_paths(self, rel_paths: list[str]) -> int:
        """Clear audio_rel_path references for removed clip files while keeping transcript rows."""
        cleaned = [p for p in rel_paths if p]
        if not cleaned:
            return 0
        total = 0
        with self._lock:
            conn = self._require_conn()
            for idx in range(0, len(cleaned), 400):
                batch = cleaned[idx : idx + 400]
                placeholders = ",".join("?" for _ in batch)
                cur = conn.execute(
                    f"UPDATE transcript_turns SET audio_rel_path = '' WHERE audio_rel_path IN ({placeholders})",
                    tuple(batch),
                )
                total += int(cur.rowcount)
            conn.commit()
        return total

    def clear_all_turn_audio_paths(self, exclude_meeting_id: Optional[str] = None) -> int:
        """Clear all audio_rel_path references, optionally preserving an actively recording meeting."""
        with self._lock:
            conn = self._require_conn()
            if exclude_meeting_id:
                cur = conn.execute(
                    "UPDATE transcript_turns SET audio_rel_path = '' "
                    "WHERE audio_rel_path != '' AND meeting_id != ?",
                    (exclude_meeting_id,),
                )
            else:
                cur = conn.execute(
                    "UPDATE transcript_turns SET audio_rel_path = '' WHERE audio_rel_path != ''"
                )
            conn.commit()
            return int(cur.rowcount)

    def update_turns_speaker(
        self,
        meeting_id: str,
        speaker_id: str,
        new_name: str,
        new_role: str,
    ) -> int:
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute(
                """
                UPDATE transcript_turns
                SET speaker_name = ?, speaker_role = ?
                WHERE meeting_id = ? AND speaker_id = ?
                """,
                (new_name, new_role, meeting_id, speaker_id),
            )
            conn.commit()
            return int(cur.rowcount)

    def merge_turns_speaker(
        self,
        meeting_id: str,
        from_speaker_id: str,
        to_speaker_id: str,
        new_name: str,
        new_role: str,
    ) -> int:
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute(
                """
                UPDATE transcript_turns
                SET speaker_id = ?, speaker_name = ?, speaker_role = ?
                WHERE meeting_id = ? AND speaker_id = ?
                """,
                (to_speaker_id, new_name, new_role, meeting_id, from_speaker_id),
            )
            conn.commit()
            return int(cur.rowcount)

    def save_summary(
        self,
        summary: MeetingSummary,
        covered_turn_ids: Optional[list[str]] = None,
    ) -> None:
        covered_json = json.dumps(list(covered_turn_ids or []), ensure_ascii=False)
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO meeting_summaries (
                    meeting_id, is_incremental, content_markdown,
                    model_used, provider_used, turn_count_covered,
                    covered_turn_ids_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    summary.meeting_id,
                    1 if summary.is_incremental else 0,
                    summary.content_markdown,
                    summary.model_used,
                    summary.provider_used,
                    summary.turn_count_covered,
                    covered_json,
                    summary.created_at,
                ),
            )
            conn.commit()

    def list_summaries(self, meeting_id: str) -> list[MeetingSummary]:
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                "SELECT * FROM meeting_summaries WHERE meeting_id = ? ORDER BY id DESC",
                (meeting_id,),
            ).fetchall()
            return [self._row_to_summary(r) for r in rows]

    def get_latest_incremental_state(
        self, meeting_id: str
    ) -> tuple[Optional[MeetingSummary], list[str]]:
        """Return the latest incremental summary and its persisted covered turn IDs."""
        with self._lock:
            conn = self._require_conn()
            row = conn.execute(
                """
                SELECT * FROM meeting_summaries
                WHERE meeting_id = ? AND is_incremental = 1
                ORDER BY id DESC
                LIMIT 1
                """,
                (meeting_id,),
            ).fetchone()
            if row is None:
                return None, []
            summary = self._row_to_summary(row)
            raw_ids = row["covered_turn_ids_json"] if "covered_turn_ids_json" in row.keys() else "[]"
            try:
                parsed = json.loads(raw_ids or "[]")
                covered_ids = [str(item) for item in parsed] if isinstance(parsed, list) else []
            except (TypeError, json.JSONDecodeError):
                covered_ids = []
            return summary, covered_ids

    @staticmethod
    def _row_to_summary(row: sqlite3.Row) -> MeetingSummary:
        return MeetingSummary(
            meeting_id=str(row["meeting_id"]),
            is_incremental=bool(row["is_incremental"]),
            content_markdown=str(row["content_markdown"]),
            model_used=str(row["model_used"]),
            provider_used=str(row["provider_used"]),
            turn_count_covered=int(row["turn_count_covered"]),
            created_at=str(row["created_at"]),
        )

    def upsert_voiceprint(self, profile: SpeakerProfile) -> None:
        if profile.embedding is None:
            raise ValueError("Cannot persist voiceprint without embedding vector.")
        vec = np.asarray(profile.embedding, dtype=np.float32).reshape(-1)
        now_iso = datetime.now(timezone.utc).isoformat()
        with self._lock:
            conn = self._require_conn()
            conn.execute(
                """
                INSERT INTO speaker_voiceprints (
                    speaker_id, display_name, role, embedding_blob,
                    embedding_dim, sample_count, updated_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(speaker_id) DO UPDATE SET
                    display_name = excluded.display_name,
                    role = excluded.role,
                    embedding_blob = excluded.embedding_blob,
                    embedding_dim = excluded.embedding_dim,
                    sample_count = excluded.sample_count,
                    updated_at = excluded.updated_at
                """,
                (
                    profile.speaker_id,
                    profile.display_name,
                    profile.role,
                    vec.tobytes(),
                    int(vec.size),
                    profile.sample_count,
                    now_iso,
                ),
            )
            conn.commit()

    def list_voiceprints(self) -> list[SpeakerProfile]:
        with self._lock:
            conn = self._require_conn()
            rows = conn.execute(
                "SELECT * FROM speaker_voiceprints ORDER BY updated_at DESC"
            ).fetchall()
            profiles: list[SpeakerProfile] = []
            for r in rows:
                emb = np.frombuffer(r["embedding_blob"], dtype=np.float32).copy()
                profiles.append(
                    SpeakerProfile(
                        speaker_id=str(r["speaker_id"]),
                        display_name=str(r["display_name"]),
                        role=str(r["role"]),
                        is_local_user=False,
                        is_registered=True,
                        embedding=emb,
                        sample_count=int(r["sample_count"]),
                    )
                )
            return profiles

    def delete_voiceprint(self, speaker_id: str) -> bool:
        with self._lock:
            conn = self._require_conn()
            cur = conn.execute(
                "DELETE FROM speaker_voiceprints WHERE speaker_id = ?", (speaker_id,)
            )
            conn.commit()
            return cur.rowcount > 0

    def checkpoint(self) -> None:
        """Flush WAL frames into the main SQLite database file before backup or migration."""
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                    self._conn.commit()
                except sqlite3.Error:
                    pass

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                try:
                    self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                except sqlite3.Error:
                    pass
                self._conn.close()
                self._conn = None

    @staticmethod
    def _row_to_meeting(row: sqlite3.Row) -> MeetingSession:
        return MeetingSession(
            meeting_id=str(row["meeting_id"]),
            title=str(row["title"]),
            status=MeetingStatus(str(row["status"])),
            started_at=str(row["started_at"]),
            ended_at=row["ended_at"],
            external_meeting_code=row["external_meeting_code"],
        )

    @staticmethod
    def _row_to_turn(row: sqlite3.Row) -> TranscriptTurn:
        return TranscriptTurn(
            turn_id=str(row["turn_id"]),
            meeting_id=str(row["meeting_id"]),
            channel=AudioChannel(str(row["channel"])),
            speaker_id=str(row["speaker_id"]),
            speaker_name=str(row["speaker_name"]),
            speaker_role=str(row["speaker_role"]),
            text=str(row["text"]),
            start_ms=int(row["start_ms"]),
            end_ms=int(row["end_ms"]),
            confidence=float(row["confidence"]),
            created_at=str(row["created_at"]),
            audio_rel_path=str(row["audio_rel_path"] or "") if "audio_rel_path" in row.keys() else "",
        )
