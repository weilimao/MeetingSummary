"""Pure delta-based incremental summary helpers: cursor filtering, bounded context, and assembly."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from src.core.summary_sections import (
    collect_speaker_roster,
    format_dialogue_lines,
    strip_duplicate_heading,
)
from src.shared.config import LLMConfig
from src.shared.models import MeetingSummary, TranscriptTurn

SEGMENT_SEPARATOR = "\n\n---\n\n"
_OMIT_NOTICE = "（更早时段纪要已省略，以下为近期前序纪要作语境衔接）\n\n"

INCREMENTAL_DELTA_SYSTEM_PROMPT = """你是一位专业的实时会议纪要助手。
你将收到三部分信息：
1. 【前序已生成纪要】（如有）：仅用于了解此前已确认的背景与术语口径，绝对禁止在输出中重复或重写旧条目；
2. 【紧邻前序衔接发言】（如有）：仅用于理解代词指代与话题承接（如“这个方案”“刚才那条”），绝对禁止总结入本次输出；
3. 【本时段新增会议对话】（格式：[HH:MM:SS][姓名(角色)]: 内容）：这是本次唯一需要提炼输出的核心主内容。

请**仅针对【本时段新增会议对话】**输出本时段的中文增量会议纪要正文（不要输出重复的时段大标题），按以下结构精炼呈现：
1. **新增核心议题与结论**：按点归纳本时段新讨论的业务规则、方案细节、数据口径、结论及 `[HH:MM:SS]` 时间锚点；若是对前序结论的修正或推翻，请明确标注“变更/补充：……”。
2. **分角色新增观点**：按说话人/角色列出本时段新发表的核心立场、诉求或补充意见，严禁张冠李戴。
3. **新增/更新待办与待确认事项**：列出本时段新产生的任务、待澄清点、责任人（对应到具体发言人/角色）和截止时间（如有）。
要求：客观忠实于原话，严禁编造；若某一项在本时段确实无新增内容，可直接写“无”或省略该项；若本时段仅为寒暄、测试或无实质信息，仅简短说明即可，切勿凑字数。"""


@dataclass(frozen=True, slots=True)
class IncrementalPromptConfig:
    """Bounded context and batching parameters for delta-only incremental summarization."""

    overlap_turns: int = 4
    context_max_chars: int = 3000
    max_batch_turns: int = 80
    max_batch_chars: int = 8000

    @classmethod
    def from_llm_config(cls, llm_cfg: LLMConfig) -> "IncrementalPromptConfig":
        """Build IncrementalPromptConfig from application LLMConfig."""
        return cls(
            overlap_turns=max(0, int(llm_cfg.incremental_overlap_turns)),
            context_max_chars=max(0, int(llm_cfg.incremental_context_max_chars)),
            max_batch_turns=max(1, int(llm_cfg.incremental_max_batch_turns)),
            max_batch_chars=max(1000, int(llm_cfg.incremental_max_batch_chars)),
        )


def _turn_ts(turn: TranscriptTurn) -> str:
    sec = max(0, turn.start_ms // 1000)
    mm, ss = divmod(sec, 60)
    hh, mm = divmod(mm, 60)
    return f"{hh:02d}:{mm:02d}:{ss:02d}"


def select_uncovered_turns(
    non_empty_turns: list[TranscriptTurn],
    latest_summary: Optional[MeetingSummary],
    covered_turn_ids: list[str],
) -> tuple[list[TranscriptTurn], list[str]]:
    """Return (uncovered_turns, prior_covered_ids), supporting both cursor IDs and legacy counts."""
    if covered_turn_ids:
        deduped_ids = list(dict.fromkeys(covered_turn_ids))
        covered_set = set(deduped_ids)
        uncovered = [t for t in non_empty_turns if t.turn_id not in covered_set]
        return uncovered, deduped_ids

    if latest_summary is not None and latest_summary.turn_count_covered > 0:
        cutoff = min(len(non_empty_turns), latest_summary.turn_count_covered)
        prior_ids = [t.turn_id for t in non_empty_turns[:cutoff]]
        return non_empty_turns[cutoff:], prior_ids

    return list(non_empty_turns), []


def split_incremental_batches(
    uncovered_turns: list[TranscriptTurn],
    max_batch_turns: int,
    max_batch_chars: int,
) -> list[list[TranscriptTurn]]:
    """Split uncovered turns into bounded batches without breaking a single utterance."""
    if not uncovered_turns:
        return []
    turn_limit = max(1, int(max_batch_turns))
    char_limit = max(500, int(max_batch_chars))

    batches: list[list[TranscriptTurn]] = []
    current: list[TranscriptTurn] = []
    current_chars = 0

    for turn in uncovered_turns:
        line_len = len(turn.format_for_llm()) + 1
        would_exceed_turns = len(current) >= turn_limit
        would_exceed_chars = current and (current_chars + line_len > char_limit)
        if would_exceed_turns or would_exceed_chars:
            batches.append(current)
            current = [turn]
            current_chars = line_len
        else:
            current.append(turn)
            current_chars += line_len

    if current:
        batches.append(current)
    return batches


def extract_overlap_turns(
    all_turns: list[TranscriptTurn],
    batch: list[TranscriptTurn],
    covered_ids: set[str],
    overlap_limit: int,
) -> list[TranscriptTurn]:
    """Return up to overlap_limit covered turns immediately preceding batch[0] for pronoun continuity."""
    if overlap_limit <= 0 or not batch or not covered_ids:
        return []
    first_id = batch[0].turn_id
    first_idx = next((idx for idx, t in enumerate(all_turns) if t.turn_id == first_id), 0)
    preceding_covered = [t for t in all_turns[:first_idx] if t.turn_id in covered_ids]
    return preceding_covered[-overlap_limit:]


def trim_previous_summary(previous_markdown: Optional[str], max_chars: int) -> str:
    """Keep trailing incremental sections within max_chars so prompt input stays bounded."""
    text = (previous_markdown or "").strip()
    if not text or max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text

    budget = max(80, max_chars - len(_OMIT_NOTICE))
    segments = [seg.strip() for seg in text.split(SEGMENT_SEPARATOR) if seg.strip()]

    kept_reversed: list[str] = []
    used = 0
    for seg in reversed(segments):
        extra = len(seg) + (len(SEGMENT_SEPARATOR) if kept_reversed else 0)
        if kept_reversed and used + extra > budget:
            break
        if not kept_reversed and len(seg) > budget:
            tail = seg[-budget:]
            nl = tail.find("\n")
            if 0 <= nl < len(tail) - 1:
                tail = tail[nl + 1 :]
            kept_reversed.append(tail.strip())
            break
        kept_reversed.append(seg)
        used += extra

    kept_text = SEGMENT_SEPARATOR.join(reversed(kept_reversed)).strip()
    return f"{_OMIT_NOTICE}{kept_text}"


def build_incremental_delta_prompts(
    batch: list[TranscriptTurn],
    all_turns: list[TranscriptTurn],
    previous_markdown: Optional[str],
    overlap_turns: list[TranscriptTurn],
    cfg: IncrementalPromptConfig,
) -> tuple[str, str]:
    """Build (system_prompt, user_prompt) focusing on new turns with bounded auxiliary context."""
    roster = collect_speaker_roster(all_turns)
    roster_text = "\n".join(f"- {item}" for item in roster) if roster else "- （未识别到明确发言人）"
    trimmed_prev = trim_previous_summary(previous_markdown, cfg.context_max_chars)
    overlap_lines = format_dialogue_lines(overlap_turns)
    new_lines = format_dialogue_lines(batch)

    start_ts = _turn_ts(batch[0])
    end_ts = _turn_ts(batch[-1])

    sections: list[str] = [f"【当前参会发言人清单（共 {len(roster)} 位）】\n{roster_text}"]
    if trimmed_prev:
        sections.append(
            f"【前序已生成纪要（仅作背景参考，严禁在输出中重复）】\n{trimmed_prev}"
        )
    if overlap_lines:
        sections.append(
            "【紧邻前序衔接发言（仅作语境与指代理解参考，严禁总结入本次输出）】\n"
            + "\n".join(overlap_lines)
        )
    sections.append(
        f"【本时段新增会议对话（核心主内容：{start_ts} ~ {end_ts}，共 {len(batch)} 条）】\n"
        + "\n".join(new_lines)
    )
    sections.append("请仅针对【本时段新增会议对话】输出本时段的增量会议纪要正文：")
    return INCREMENTAL_DELTA_SYSTEM_PROMPT, "\n\n".join(sections)


def format_incremental_segment(
    delta_markdown: str,
    batch: list[TranscriptTurn],
    cumulative_covered_count: int,
) -> str:
    """Wrap raw LLM delta output with a deterministic time-window heading."""
    start_ts = _turn_ts(batch[0])
    end_ts = _turn_ts(batch[-1])
    heading = f"### 增量时段 [{start_ts} ~ {end_ts}]（新增 {len(batch)} 条，累计覆盖 {cumulative_covered_count} 条）"
    cleaned = strip_duplicate_heading(delta_markdown, "### 增量时段")
    cleaned = strip_duplicate_heading(cleaned, "# 实时增量纪要")
    body = cleaned.strip()
    return f"{heading}\n\n{body}" if body else heading


def append_incremental_markdown(previous_markdown: Optional[str], segment_markdown: str) -> str:
    """Deterministically append a new incremental segment onto existing cumulative markdown."""
    prev = (previous_markdown or "").strip()
    seg = segment_markdown.strip()
    if not prev:
        return seg
    if not seg:
        return prev
    return f"{prev}{SEGMENT_SEPARATOR}{seg}"
