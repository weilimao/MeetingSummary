"""Cross-meeting summary merging and streamed Q&A grounded in multiple meeting summaries."""

from __future__ import annotations

from dataclasses import dataclass
from typing import AsyncIterator, Literal, Optional

from src.core.meeting_exporter import split_latest_summaries
from src.core.qa_history import (
    OptionalSequence,
    build_qa_chat_messages,
    build_qa_system_prompt,
    stream_llm_chat,
)
from src.shared.interfaces import LLMProvider, StorageRepo
from src.shared.models import MeetingSession

SourceKind = Literal["final", "incremental", "transcript"]
PreferSummaryKind = Literal["auto", "prefer_incremental", "final", "incremental"]

SOURCE_LABELS: dict[SourceKind, str] = {
    "final": "完整会议纪要",
    "incremental": "实时增量纪要",
    "transcript": "原始逐字稿",
}

MERGED_QA_SYSTEM_PROMPT = """你是跨会议 AI 纪要助手。请严格根据提供的多场已合并会议纪要（含未总结会议的原始逐字稿）回答用户提问。
要求：
1. 回答时明确指出每条结论或待办源自哪一场会议（写明会议名称及时间）以及相关发言人/角色；
2. 若多场会议围绕同一事项有前后推进、方案变更或补充澄清，请按时间顺序梳理演变脉络；
3. 若所有提供的会议内容中均未提及该问题，请直接回答“所选会议内容中未提及”，严禁编造。"""


@dataclass(slots=True)
class MergedSummarySource:
    """Metadata describing one meeting's selected source included in a merged context."""

    meeting_id: str
    title: str
    started_at: str
    ended_at: str | None
    summary_kind: SourceKind
    summary_label: str
    available_kinds: list[SourceKind]
    char_count: int


@dataclass(slots=True)
class MergedSummariesResult:
    """Combined Markdown context and provenance metadata across multiple meetings."""

    merged_markdown: str
    sources: list[MergedSummarySource]
    skipped: list[dict[str, str]]
    truncated: bool


def _dedupe_preserve_order(meeting_ids: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for mid in meeting_ids:
        cleaned = (mid or "").strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            ordered.append(cleaned)
    return ordered


def _resolve_meeting_content(
    repo: StorageRepo,
    meeting_id: str,
    prefer_kind: PreferSummaryKind,
    override_kind: Optional[SourceKind],
) -> tuple[Optional[SourceKind], str, list[SourceKind]]:
    summaries = repo.list_summaries(meeting_id)
    latest_final, latest_inc = split_latest_summaries(summaries)

    candidates: dict[SourceKind, str] = {}
    available_kinds: list[SourceKind] = []

    if latest_final and latest_final.content_markdown.strip():
        candidates["final"] = latest_final.content_markdown.strip()
        available_kinds.append("final")
    if latest_inc and latest_inc.content_markdown.strip():
        candidates["incremental"] = latest_inc.content_markdown.strip()
        available_kinds.append("incremental")

    if not candidates or override_kind == "transcript":
        turns = repo.list_turns(meeting_id)
        dialogue = "\n".join(t.format_for_llm() for t in turns if t.text.strip()).strip()
        if dialogue:
            candidates["transcript"] = dialogue
            available_kinds.append("transcript")

    if override_kind and override_kind in candidates:
        return override_kind, candidates[override_kind], available_kinds

    priority_map: dict[PreferSummaryKind, tuple[SourceKind, ...]] = {
        "auto": ("final", "incremental", "transcript"),
        "prefer_incremental": ("incremental", "final", "transcript"),
        "final": ("final",),
        "incremental": ("incremental",),
    }
    for kind in priority_map.get(prefer_kind, ("final", "incremental", "transcript")):
        if kind in candidates:
            return kind, candidates[kind], available_kinds

    return None, "", available_kinds


def _format_meeting_period(meeting: MeetingSession) -> str:
    start = meeting.started_at[:16].replace("T", " ") if meeting.started_at else "-"
    if meeting.ended_at:
        end = meeting.ended_at[:16].replace("T", " ")
        return f"{start} ~ {end}"
    return start


def build_merged_summaries(
    repo: StorageRepo,
    meeting_ids: list[str],
    prefer_kind: PreferSummaryKind = "auto",
    source_overrides: Optional[dict[str, SourceKind]] = None,
    max_total_chars: int = 60000,
) -> MergedSummariesResult:
    """Collect, prioritize, and merge summaries/transcripts from multiple meetings into one Markdown document."""
    ordered_ids = _dedupe_preserve_order(meeting_ids)
    if not ordered_ids:
        raise ValueError("请至少选择 1 场会议记录。")
    if len(ordered_ids) > 20:
        raise ValueError("单次最多合并 20 场会议纪要，请精简选择范围。")

    overrides = source_overrides or {}
    raw_entries: list[tuple[MeetingSession, SourceKind, str, list[SourceKind]]] = []
    skipped: list[dict[str, str]] = []

    for mid in ordered_ids:
        meeting = repo.get_meeting(mid)
        if meeting is None:
            skipped.append({"meeting_id": mid, "title": mid, "reason": "会议记录不存在"})
            continue
        kind, body, available = _resolve_meeting_content(
            repo=repo,
            meeting_id=mid,
            prefer_kind=prefer_kind,
            override_kind=overrides.get(mid),
        )
        if kind is None or not body:
            skipped.append(
                {
                    "meeting_id": mid,
                    "title": meeting.title or mid,
                    "reason": "无可用纪要与发言记录",
                }
            )
            continue
        raw_entries.append((meeting, kind, body, available))

    if not raw_entries:
        raise ValueError("所选会议均无可用的会议纪要或发言记录。")

    header = f"# 跨会议合并纪要（共 {len(raw_entries)} 场）\n"
    raw_total = sum(len(entry[2]) for entry in raw_entries)
    truncated = raw_total > max_total_chars
    per_entry_limit = (
        max(1200, (max_total_chars - 1000) // len(raw_entries))
        if truncated
        else max_total_chars
    )

    sections: list[str] = [header]
    sources: list[MergedSummarySource] = []

    for idx, (meeting, kind, raw_body, available) in enumerate(raw_entries, start=1):
        label = SOURCE_LABELS[kind]
        period = _format_meeting_period(meeting)
        body = raw_body
        if truncated and len(body) > per_entry_limit:
            body = f"{body[:per_entry_limit].rstrip()}\n\n...[因合并上下文总长度限制，该场内容后半部分已省略]..."

        sections.append(
            f"## 会议 {idx}：{meeting.title or '未命名会议'}（{period} · {label}）\n\n{body}"
        )
        sources.append(
            MergedSummarySource(
                meeting_id=meeting.meeting_id,
                title=meeting.title or "未命名会议",
                started_at=meeting.started_at,
                ended_at=meeting.ended_at,
                summary_kind=kind,
                summary_label=label,
                available_kinds=available,
                char_count=len(body),
            )
        )

    merged_markdown = "\n\n---\n\n".join(sections).strip()
    return MergedSummariesResult(
        merged_markdown=merged_markdown,
        sources=sources,
        skipped=skipped,
        truncated=truncated,
    )


async def stream_merged_qa(
    llm: LLMProvider,
    repo: StorageRepo,
    meeting_ids: list[str],
    question: str,
    prefer_kind: PreferSummaryKind = "auto",
    source_overrides: Optional[dict[str, SourceKind]] = None,
    max_total_chars: int = 60000,
    history: OptionalSequence = None,
) -> AsyncIterator[str]:
    """Stream an AI answer grounded in merged summaries across multiple meetings."""
    cleaned_q = question.strip()
    if not cleaned_q:
        raise ValueError("提问内容不能为空。")
    merged = build_merged_summaries(
        repo=repo,
        meeting_ids=meeting_ids,
        prefer_kind=prefer_kind,
        source_overrides=source_overrides,
        max_total_chars=max_total_chars,
    )
    context_block = f"【已合并会议内容】\n{merged.merged_markdown}"
    messages = build_qa_chat_messages(context_block, cleaned_q, history=history)
    system_prompt = build_qa_system_prompt(MERGED_QA_SYSTEM_PROMPT, has_history=len(messages) > 1)
    async for delta in stream_llm_chat(llm, system_prompt, messages):
        yield delta
