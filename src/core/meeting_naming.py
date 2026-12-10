"""Default timestamped meeting naming and AI title generation helpers."""

from __future__ import annotations

from datetime import datetime
import re
from typing import Optional

from src.shared.models import TranscriptTurn

DEFAULT_TITLE_PREFIX = "会议"

_STATIC_DEFAULT_TITLES = frozenset(
    {
        "会议记录",
        "AI 会议纪要",
        "腾讯会议纪要",
        "未命名会议",
    }
)

_DEFAULT_DATED_TITLE_RE = re.compile(
    r"^会议\s+(?:\d{4}-)?\d{2}-\d{2}\s+\d{2}:\d{2}$"
)

_TITLE_PREFIX_RE = re.compile(
    r"^(?:会议名称|会议主题|主题|标题|Meeting\s*Title|Title)\s*[:：\-]\s*",
    re.IGNORECASE,
)

TITLE_GENERATION_SYSTEM_PROMPT = (
    "你是一位精准的会议记录命名助手。请根据提供的会议内容，提炼一个最能概括本次会议核心议题的简洁名称。\n"
    "严格要求：\n"
    "1. 仅输出会议名称本身，严禁输出“会议名称：”“主题：”等前缀、引号、书名号、Markdown 标题符号(#)或任何解释；\n"
    "2. 长度控制在 6~22 个汉字以内（总长不超过 36 个字符），具体且有辨识度，避免“会议讨论”“日常沟通”等空泛词；\n"
    "3. 严禁虚构未在内容中出现的项目名或人名。"
)


def format_default_meeting_title(dt: Optional[datetime] = None) -> str:
    """Format default meeting title as `会议 YYYY-MM-DD HH:mm` in local timezone."""
    target = dt.astimezone() if dt is not None else datetime.now().astimezone()
    return f"{DEFAULT_TITLE_PREFIX} {target.strftime('%Y-%m-%d %H:%M')}"


def is_default_meeting_title(title: Optional[str]) -> bool:
    """Return True when title is empty, a legacy placeholder, or an auto-timestamped default."""
    cleaned = (title or "").strip()
    if not cleaned:
        return True
    if cleaned in _STATIC_DEFAULT_TITLES:
        return True
    return bool(_DEFAULT_DATED_TITLE_RE.match(cleaned))


def resolve_start_meeting_title(
    raw_title: Optional[str],
    dt: Optional[datetime] = None,
) -> str:
    """Resolve meeting title at start, replacing empty/legacy placeholders with `会议 + 时间`."""
    cleaned = (raw_title or "").strip()
    if not cleaned or cleaned in _STATIC_DEFAULT_TITLES:
        return format_default_meeting_title(dt)
    return cleaned[:120]


def sample_dialogue_for_title(
    turns: list[TranscriptTurn],
    max_chars: int = 3000,
) -> str:
    """Select bounded representative transcript lines (preserving start/end) for title generation."""
    lines = [t.format_for_llm() for t in turns if t.text.strip()]
    if not lines:
        return ""
    joined = "\n".join(lines)
    if len(joined) <= max_chars:
        return joined

    budget = max(400, max_chars)
    total = len(lines)
    head_indices = [0, 1] if total > 1 else [0]
    tail_indices = [total - 2, total - 1] if total > 3 else ([total - 1] if total > 2 else [])
    chosen: list[int] = []
    seen: set[int] = set()
    used_chars = 0

    def _try_add(idx: int) -> bool:
        nonlocal used_chars
        if idx in seen or idx < 0 or idx >= total:
            return False
        line_cost = len(lines[idx]) + 1
        if chosen and used_chars + line_cost > budget:
            return False
        seen.add(idx)
        chosen.append(idx)
        used_chars += line_cost
        return True

    for idx in head_indices + tail_indices:
        _try_add(idx)

    if total > 4:
        step = max(1, total // 16)
        for idx in range(2, total - 2, step):
            if not _try_add(idx):
                break

    chosen.sort()
    return "\n".join(lines[idx] for idx in chosen)


def build_meeting_title_prompts(
    turns: list[TranscriptTurn],
    summary_markdown: Optional[str] = None,
) -> tuple[str, str]:
    """Build system and user prompts for concise AI meeting title generation."""
    summary_text = (summary_markdown or "").strip()
    if summary_text:
        clipped_summary = summary_text[:2500]
        user_prompt = (
            "请根据以下会议纪要内容，生成本次会议的核心主题名称：\n\n"
            f"{clipped_summary}"
        )
        return TITLE_GENERATION_SYSTEM_PROMPT, user_prompt

    dialogue = sample_dialogue_for_title(turns, max_chars=3000)
    if not dialogue:
        raise ValueError("No transcript content available to generate meeting title.")
    user_prompt = (
        "请根据以下会议逐字稿对话内容，提炼生成本次会议的核心主题名称：\n\n"
        f"{dialogue}"
    )
    return TITLE_GENERATION_SYSTEM_PROMPT, user_prompt


def sanitize_generated_title(raw_title: str, max_length: int = 48) -> str:
    """Clean LLM title output by stripping quotes, markdown markers, and label prefixes."""
    if not raw_title:
        return ""
    first_line = ""
    for line in raw_title.splitlines():
        candidate = line.strip()
        if candidate:
            first_line = candidate
            break
    if not first_line:
        return ""

    cleaned = re.sub(r"^[#>*\-\d.\s]+", "", first_line).strip()
    cleaned = _TITLE_PREFIX_RE.sub("", cleaned).strip()
    cleaned = cleaned.rstrip("。.,，；;：:！!？?")
    cleaned = cleaned.strip("\"'`“”‘’「」『』《》【】[]")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    cleaned = cleaned.rstrip("。.,，；;：:！!？?")
    cleaned = cleaned[:max_length].strip()
    if not cleaned or is_default_meeting_title(cleaned):
        return ""
    return cleaned
