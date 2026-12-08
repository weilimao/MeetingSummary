"""Meeting archive parser and importer supporting exported Markdown, generic text, and JSON."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Optional
import uuid

from src.core.meeting_exporter import save_meeting_archive
from src.shared.interfaces import StorageRepo
from src.shared.models import (
    AudioChannel,
    MeetingSession,
    MeetingStatus,
    MeetingSummary,
    TranscriptTurn,
)

_SECTION_HEADERS = {
    "## 完整会议纪要": "final",
    "## 实时增量纪要": "incremental",
    "## 分角色逐字稿": "transcript",
}

_SUMMARY_META_RE = re.compile(
    r"^>\s*模型:\s*`?([^`|｜\n]+?)`?\s*[|｜]\s*覆盖发言:\s*(\d+)\s*条\s*[|｜]\s*生成时间:\s*(.+?)\s*$"
)
_TURN_LINE_RE = re.compile(
    r"^(?:-\s*)?\[(\d{1,2}):(\d{2}):(\d{2})\]\[([^\]]+?)\]:\s*(.*)$"
)
_SPEAKER_ROLE_RE = re.compile(r"^(.*?)\(([^()]+)\)$")


@dataclass(slots=True)
class ImportedMeetingResult:
    """Summary of a persisted imported meeting session."""

    meeting: MeetingSession
    turn_count: int
    has_final_summary: bool
    has_incremental_summary: bool
    archive_path: Optional[str]


def _derive_title_from_filename(filename: str) -> str:
    stem = Path(filename).stem.strip()
    stem = re.sub(r"^\d{8}_", "", stem)
    stem = re.sub(r"_mtg_[a-zA-Z0-9]+$", "", stem)
    stem = stem.replace("_", " ").strip()
    return stem[:120] or "导入会议记录"


def _parse_speaker_part(raw_speaker: str) -> tuple[str, str]:
    cleaned = raw_speaker.strip()
    match = _SPEAKER_ROLE_RE.match(cleaned)
    if match:
        name = match.group(1).strip() or "发言人"
        role = match.group(2).strip()
        return name, role
    return cleaned or "发言人", ""


def _infer_channel(speaker_name: str, speaker_role: str) -> AudioChannel:
    if "本地" in speaker_role or speaker_name.startswith("本地") or speaker_name == "我":
        return AudioChannel.LOCAL_MIC
    return AudioChannel.REMOTE_LOOPBACK


def _parse_turn_lines(lines: list[str], meeting_id: str) -> list[TranscriptTurn]:
    turns: list[TranscriptTurn] = []
    speaker_ids: dict[tuple[AudioChannel, str], str] = {}
    local_idx = 0
    remote_idx = 0

    for raw_line in lines:
        stripped = raw_line.strip()
        if not stripped or stripped == "_暂无发言记录_":
            continue
        match = _TURN_LINE_RE.match(stripped)
        if match:
            hh, mm, ss = int(match.group(1)), int(match.group(2)), int(match.group(3))
            start_ms = (hh * 3600 + mm * 60 + ss) * 1000
            speaker_name, speaker_role = _parse_speaker_part(match.group(4))
            channel = _infer_channel(speaker_name, speaker_role)
            key = (channel, speaker_name)
            if key not in speaker_ids:
                if channel == AudioChannel.LOCAL_MIC:
                    local_idx += 1
                    speaker_ids[key] = f"local_imp_{local_idx}"
                else:
                    remote_idx += 1
                    speaker_ids[key] = f"rem_imp_{remote_idx}"

            text = match.group(5).strip()
            turns.append(
                TranscriptTurn(
                    turn_id=f"turn_{uuid.uuid4().hex[:10]}",
                    meeting_id=meeting_id,
                    channel=channel,
                    speaker_id=speaker_ids[key],
                    speaker_name=speaker_name,
                    speaker_role=speaker_role,
                    text=text,
                    start_ms=start_ms,
                    end_ms=start_ms + 2000,
                )
            )
        elif turns:
            turns[-1].text = f"{turns[-1].text}\n{stripped}".strip()

    return [t for t in turns if t.text.strip()]


def _parse_summary_section(
    lines: list[str],
    meeting_id: str,
    is_incremental: bool,
) -> Optional[MeetingSummary]:
    idx = 0
    while idx < len(lines) and not lines[idx].strip():
        idx += 1
    if idx >= len(lines):
        return None

    model_used = "imported"
    turn_count_covered = 0
    created_at = datetime.now(timezone.utc).isoformat()

    meta_match = _SUMMARY_META_RE.match(lines[idx].strip())
    if meta_match:
        model_used = meta_match.group(1).strip() or "imported"
        turn_count_covered = int(meta_match.group(2))
        parsed_time = meta_match.group(3).strip()
        if parsed_time and parsed_time != "None":
            created_at = parsed_time
        idx += 1

    body = "\n".join(lines[idx:]).strip()
    if not body:
        return None

    return MeetingSummary(
        meeting_id=meeting_id,
        is_incremental=is_incremental,
        content_markdown=body,
        model_used=model_used,
        provider_used="import",
        turn_count_covered=turn_count_covered,
        created_at=created_at,
    )


def _parse_markdown_archive(
    content: str,
    filename: str,
    meeting_id: str,
) -> tuple[MeetingSession, list[TranscriptTurn], list[MeetingSummary]]:
    normalized = content.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")

    title = ""
    started_at = ""
    ended_at: Optional[str] = None
    sections: dict[str, list[str]] = {}
    preamble_lines: list[str] = []
    current_section: Optional[str] = None

    for line in lines:
        stripped = line.strip()
        if stripped in _SECTION_HEADERS:
            current_section = _SECTION_HEADERS[stripped]
            sections.setdefault(current_section, [])
            continue

        if current_section is not None:
            sections[current_section].append(line)
            continue

        if not title and stripped.startswith("# "):
            title = stripped[2:].strip()[:120]
            continue
        if stripped.startswith("- 开始时间:"):
            started_at = stripped.split(":", 1)[1].strip()
            continue
        if stripped.startswith("- 结束时间:"):
            ended_at = stripped.split(":", 1)[1].strip() or None
            continue
        if stripped.startswith("- 会议ID:") or stripped.startswith("- 状态:") or stripped.startswith("- 发言条数:"):
            continue
        preamble_lines.append(line)

    now_iso = datetime.now(timezone.utc).isoformat()
    resolved_title = title or _derive_title_from_filename(filename)
    resolved_start = started_at or now_iso
    resolved_end = ended_at or resolved_start

    session = MeetingSession(
        meeting_id=meeting_id,
        title=resolved_title,
        status=MeetingStatus.ENDED,
        started_at=resolved_start,
        ended_at=resolved_end,
    )

    turns: list[TranscriptTurn] = []
    summaries: list[MeetingSummary] = []

    if sections:
        if "transcript" in sections:
            turns = _parse_turn_lines(sections["transcript"], meeting_id)
        if "final" in sections:
            fin = _parse_summary_section(sections["final"], meeting_id, is_incremental=False)
            if fin is not None:
                summaries.append(fin)
        if "incremental" in sections:
            inc = _parse_summary_section(sections["incremental"], meeting_id, is_incremental=True)
            if inc is not None:
                summaries.append(inc)
    else:
        turns = _parse_turn_lines(preamble_lines, meeting_id)
        non_turn_lines = [
            ln for ln in preamble_lines if ln.strip() and not _TURN_LINE_RE.match(ln.strip())
        ]
        fallback_body = "\n".join(non_turn_lines).strip()
        if fallback_body:
            summaries.append(
                MeetingSummary(
                    meeting_id=meeting_id,
                    is_incremental=False,
                    content_markdown=fallback_body,
                    model_used="imported",
                    provider_used="import",
                    turn_count_covered=len(turns),
                    created_at=now_iso,
                )
            )

    if not turns and not summaries:
        raise ValueError(f"文件「{filename}」内容为空或未识别到有效的会议纪要与逐字稿。")

    return session, turns, summaries


def _parse_json_archive(
    content: str,
    filename: str,
    meeting_id: str,
) -> tuple[MeetingSession, list[TranscriptTurn], list[MeetingSummary]]:
    try:
        data = json.loads(content)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 文件「{filename}」格式无效: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"JSON 文件「{filename}」根节点必须为对象。")

    meta = data.get("meeting") if isinstance(data.get("meeting"), dict) else data
    now_iso = datetime.now(timezone.utc).isoformat()
    title = str(meta.get("title") or "").strip()[:120] or _derive_title_from_filename(filename)
    started_at = str(meta.get("started_at") or "").strip() or now_iso
    ended_at = str(meta.get("ended_at") or "").strip() or started_at

    session = MeetingSession(
        meeting_id=meeting_id,
        title=title,
        status=MeetingStatus.ENDED,
        started_at=started_at,
        ended_at=ended_at,
    )

    turns: list[TranscriptTurn] = []
    raw_turns = data.get("turns") if isinstance(data.get("turns"), list) else []
    for item in raw_turns:
        if not isinstance(item, dict):
            continue
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        ch_val = str(item.get("channel") or "remote_loopback")
        channel = (
            AudioChannel.LOCAL_MIC
            if ch_val == AudioChannel.LOCAL_MIC.value
            else AudioChannel.REMOTE_LOOPBACK
        )
        turns.append(
            TranscriptTurn(
                turn_id=f"turn_{uuid.uuid4().hex[:10]}",
                meeting_id=meeting_id,
                channel=channel,
                speaker_id=str(item.get("speaker_id") or ("local_imp_1" if channel == AudioChannel.LOCAL_MIC else "rem_imp_1")),
                speaker_name=str(item.get("speaker_name") or "发言人"),
                speaker_role=str(item.get("speaker_role") or ""),
                text=text,
                start_ms=int(item.get("start_ms") or 0),
                end_ms=int(item.get("end_ms") or 0),
                created_at=str(item.get("created_at") or now_iso),
            )
        )

    summaries: list[MeetingSummary] = []
    raw_summaries = data.get("summaries") if isinstance(data.get("summaries"), list) else []
    for item in raw_summaries:
        if not isinstance(item, dict):
            continue
        md = str(item.get("content_markdown") or "").strip()
        if not md:
            continue
        summaries.append(
            MeetingSummary(
                meeting_id=meeting_id,
                is_incremental=bool(item.get("is_incremental", False)),
                content_markdown=md,
                model_used=str(item.get("model_used") or "imported"),
                provider_used=str(item.get("provider_used") or "import"),
                turn_count_covered=int(item.get("turn_count_covered") or len(turns)),
                created_at=str(item.get("created_at") or now_iso),
            )
        )

    if not turns and not summaries:
        raise ValueError(f"JSON 文件「{filename}」中未包含有效发言或纪要。")
    return session, turns, summaries


def import_meeting_from_text(
    repo: StorageRepo,
    filename: str,
    content: str,
    export_dir: Optional[str | Path] = None,
) -> ImportedMeetingResult:
    """Parse an exported meeting file (.md/.txt/.json) and persist it as a new meeting session."""
    cleaned = (content or "").strip()
    if not cleaned:
        raise ValueError(f"文件「{filename}」内容为空。")

    meeting_id = f"mtg_{uuid.uuid4().hex[:10]}"
    if filename.lower().endswith(".json") or cleaned.startswith("{"):
        session, turns, summaries = _parse_json_archive(cleaned, filename, meeting_id)
    else:
        session, turns, summaries = _parse_markdown_archive(cleaned, filename, meeting_id)

    repo.create_meeting(session)
    for turn in turns:
        repo.save_turn(turn)

    turn_ids = [t.turn_id for t in turns]
    for summary in summaries:
        covered_ids: Optional[list[str]] = None
        if summary.is_incremental and turn_ids:
            count = summary.turn_count_covered if summary.turn_count_covered > 0 else len(turn_ids)
            covered_ids = turn_ids[: min(len(turn_ids), count)]
            summary.turn_count_covered = len(covered_ids)
        repo.save_summary(summary, covered_turn_ids=covered_ids)

    archive_path: Optional[str] = None
    if export_dir is not None:
        saved_path = save_meeting_archive(export_dir, session, turns, summaries)
        archive_path = str(saved_path)

    return ImportedMeetingResult(
        meeting=session,
        turn_count=len(turns),
        has_final_summary=any(not s.is_incremental for s in summaries),
        has_incremental_summary=any(s.is_incremental for s in summaries),
        archive_path=archive_path,
    )
