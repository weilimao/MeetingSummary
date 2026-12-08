"""Meeting Markdown archive builder and local file exporter."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Optional

from src.shared.models import MeetingSession, MeetingSummary, TranscriptTurn


def split_latest_summaries(
    summaries: list[MeetingSummary],
) -> tuple[Optional[MeetingSummary], Optional[MeetingSummary]]:
    """Return (latest_final_summary, latest_incremental_summary) from newest-first summaries."""
    latest_final: Optional[MeetingSummary] = None
    latest_incremental: Optional[MeetingSummary] = None
    for summary in summaries:
        if summary.is_incremental and latest_incremental is None:
            latest_incremental = summary
        elif not summary.is_incremental and latest_final is None:
            latest_final = summary
        if latest_final is not None and latest_incremental is not None:
            break
    return latest_final, latest_incremental


def build_meeting_markdown(
    meeting: MeetingSession,
    turns: list[TranscriptTurn],
    summaries: list[MeetingSummary],
) -> str:
    """Format a complete meeting Markdown document containing summaries and attributed turns."""
    lines = [
        f"# {meeting.title}",
        "",
        f"- 会议ID: `{meeting.meeting_id}`",
        f"- 状态: {meeting.status.value}",
        f"- 开始时间: {meeting.started_at}",
    ]
    if meeting.ended_at:
        lines.append(f"- 结束时间: {meeting.ended_at}")
    lines.append(f"- 发言条数: {len(turns)}")
    lines.append("")

    latest_final, latest_incremental = split_latest_summaries(summaries)
    if latest_final is not None:
        lines.extend(
            [
                "## 完整会议纪要",
                "",
                f"> 模型: `{latest_final.model_used}` ｜ 覆盖发言: {latest_final.turn_count_covered} 条 ｜ 生成时间: {latest_final.created_at}",
                "",
                latest_final.content_markdown,
                "",
            ]
        )

    if latest_incremental is not None:
        lines.extend(
            [
                "## 实时增量纪要",
                "",
                f"> 模型: `{latest_incremental.model_used}` ｜ 覆盖发言: {latest_incremental.turn_count_covered} 条 ｜ 生成时间: {latest_incremental.created_at}",
                "",
                latest_incremental.content_markdown,
                "",
            ]
        )

    lines.extend(["## 分角色逐字稿", ""])
    if turns:
        for turn in turns:
            lines.append(f"- {turn.format_for_llm()}")
    else:
        lines.append("_暂无发言记录_")

    return "\n".join(lines)


def build_export_filename(
    meeting: MeetingSession,
    suffix: str = "",
    include_id: bool = True,
) -> str:
    """Build a filesystem-safe Markdown filename for a meeting export."""
    date_prefix = re.sub(r"[^0-9]", "", meeting.started_at[:10]) or "meeting"
    safe_title = re.sub(r'[\\/:*?"<>|\r\n\s]+', "_", meeting.title).strip("_") or "会议记录"
    safe_title = safe_title[:48]
    parts = [date_prefix, safe_title]
    if suffix:
        safe_suffix = re.sub(r'[\\/:*?"<>|\r\n\s]+', "_", suffix).strip("_")
        if safe_suffix:
            parts.append(safe_suffix)
    if include_id:
        parts.append(meeting.meeting_id)
    return "_".join(parts) + ".md"


def save_meeting_archive(
    export_dir: str | Path,
    meeting: MeetingSession,
    turns: list[TranscriptTurn],
    summaries: list[MeetingSummary],
) -> Path:
    """Persist a stable Markdown archive for a meeting inside export_dir."""
    target_dir = Path(export_dir)
    target_dir.mkdir(parents=True, exist_ok=True)

    archive_path = target_dir / build_export_filename(meeting)

    # Remove older archive variants for the same meeting_id if title was renamed
    for old_file in target_dir.glob(f"*_{meeting.meeting_id}.md"):
        if old_file != archive_path:
            old_file.unlink(missing_ok=True)

    content = build_meeting_markdown(meeting, turns, summaries)
    archive_path.write_text(content, encoding="utf-8")
    return archive_path


def delete_meeting_archive(export_dir: str | Path, meeting_id: str) -> int:
    """Remove persisted Markdown archive files belonging to meeting_id."""
    target_dir = Path(export_dir)
    if not target_dir.is_dir():
        return 0
    removed = 0
    for archive_file in target_dir.glob(f"*_{meeting_id}.md"):
        if archive_file.is_file():
            archive_file.unlink(missing_ok=True)
            removed += 1
    return removed
