"""Sectioned prompt builders and transcript chunking for detailed meeting minutes."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Optional

from src.shared.models import TranscriptTurn

DETAIL_PROFILES: dict[str, dict] = {
    "compact": {
        "label": "精简概览（适合短例会快速浏览）",
        "chunk_threshold": 16000,
        "chunk_size": 12000,
        "speaker_rule": "可合并发言极少且观点相近的辅助角色，但主要决策人和关键发言人必须单独列出。",
        "depth_rule": "提炼核心议题、关键结论与明确待办，语言精炼、重点突出。",
    },
    "standard": {
        "label": "标准结构化（适合常规周会同步）",
        "chunk_threshold": 12000,
        "chunk_size": 9000,
        "speaker_rule": "严禁合并不同发言人，需为每位参与实质讨论的发言人单独列点说明观点。",
        "depth_rule": "每个议题写清背景、讨论焦点、达成决议和关键时间点，保留重要数字与责任人。",
    },
    "detailed": {
        "label": "详尽细节（推荐，适合需求评审/技术讨论）",
        "chunk_threshold": 9000,
        "chunk_size": 7000,
        "speaker_rule": "严格逐一列出参会名单中的每一位发言人（严禁把多名发言人合并成一行简写），详细记录各自立场、诉求、疑问、顾虑与承诺。",
        "depth_rule": (
            "尽可能全面还原讨论细节：包括业务场景、业务规则、字段/接口/状态机口径、边界条件、"
            "方案对比取舍、未决分歧，并在关键要点旁保留 [HH:MM:SS] 时间锚点与必要原话依据。"
        ),
    },
    "exhaustive": {
        "label": "深度全量（适合 1~3 小时需求澄清长会）",
        "chunk_threshold": 6000,
        "chunk_size": 4500,
        "speaker_rule": "必须毫无遗漏地为每位发言人建立独立条目，逐一梳理其全部核心观点、提出的需求/变更点、质疑、约束条件及典型发言时段。",
        "depth_rule": (
            "以需求规格/澄清备忘录级别的颗粒度展开，严禁概括性略写：逐条记录需求前因后果、规则例外、"
            "数据流转、上下游依赖、历史背景、争议演化过程及最终拍板口径，尽可能保留所有原话数字、术语与 [HH:MM:SS] 时间戳。"
        ),
    },
}

_TS_PREFIX_RE = re.compile(r"^\[(\d{2}:\d{2}:\d{2})\]")


@dataclass(frozen=True, slots=True)
class DialogueChunk:
    """Contiguous slice of formatted transcript turns bounded by character budget."""

    index: int
    total: int
    start_ts: str
    end_ts: str
    text: str


@dataclass(frozen=True, slots=True)
class SectionSpec:
    """Prompt specification for one output section or sub-section pass."""

    key: str
    title: str
    heading: str
    system_prompt: str
    user_prompt: str
    emit_heading_prefix: bool = True


def get_detail_profile(detail_level: Optional[str]) -> tuple[str, dict]:
    """Normalize requested detail level and return its configuration dict."""
    key = (detail_level or "detailed").strip().lower()
    if key not in DETAIL_PROFILES:
        key = "detailed"
    return key, DETAIL_PROFILES[key]


def format_dialogue_lines(turns: list[TranscriptTurn]) -> list[str]:
    """Format non-empty transcript turns into timestamped role-attributed lines."""
    return [turn.format_for_llm() for turn in turns if turn.text.strip()]


def collect_speaker_roster(turns: list[TranscriptTurn]) -> list[str]:
    """Collect ordered unique speaker labels with utterance counts."""
    counts: dict[str, int] = {}
    for turn in turns:
        if not turn.text.strip():
            continue
        role_suffix = f"({turn.speaker_role})" if turn.speaker_role else ""
        label = f"{turn.speaker_name}{role_suffix}"
        counts[label] = counts.get(label, 0) + 1
    return [f"{label}（发言 {cnt} 次）" for label, cnt in counts.items()]


def _extract_ts(line: str, fallback: str = "00:00:00") -> str:
    match = _TS_PREFIX_RE.match(line)
    return match.group(1) if match else fallback


def split_dialogue_chunks(turns: list[TranscriptTurn], max_chars: int) -> list[DialogueChunk]:
    """Split formatted dialogue lines into ordered chunks without cutting a single turn."""
    lines = format_dialogue_lines(turns)
    if not lines:
        return []

    budget = max(1500, int(max_chars))
    raw_groups: list[list[str]] = []
    current: list[str] = []
    current_len = 0

    for line in lines:
        line_len = len(line) + 1
        if current and current_len + line_len > budget:
            raw_groups.append(current)
            current = [line]
            current_len = line_len
        else:
            current.append(line)
            current_len += line_len
    if current:
        raw_groups.append(current)

    total = len(raw_groups)
    chunks: list[DialogueChunk] = []
    for idx, group in enumerate(raw_groups, start=1):
        chunks.append(
            DialogueChunk(
                index=idx,
                total=total,
                start_ts=_extract_ts(group[0]),
                end_ts=_extract_ts(group[-1]),
                text="\n".join(group),
            )
        )
    return chunks


def build_chunk_digest_prompts(chunk: DialogueChunk, detail_level: str) -> tuple[str, str]:
    """Build prompts to extract high-fidelity facts from one time-window chunk."""
    _, profile = get_detail_profile(detail_level)
    system_prompt = (
        "你是一位严谨的资深会议记录整理专家。请对给定时间段内的带角色会议逐字稿进行高保真事实提炼。\n"
        f"细节要求：{profile['depth_rule']}\n"
        "输出必须完整保留：\n"
        "1. 本时段讨论的所有议题/需求点及起止时间点 [HH:MM:SS]；\n"
        "2. 涉及的业务规则、流程逻辑、数据结构/字段/接口口径、具体数字与约束条件；\n"
        "3. 每位发言人的关键观点、提出的问题、顾虑、争议点与明确结论；\n"
        "4. 出现的待办事项或待确认事项（标注责任人与依据时间点）。\n"
        "要求：严禁编造或主观脑补，忠实于逐字稿原话，直接输出精练结构化要点。"
    )
    user_prompt = (
        f"【时段分片 {chunk.index}/{chunk.total}（{chunk.start_ts} ~ {chunk.end_ts}）】\n"
        f"{chunk.text}\n\n请提炼本时段的高保真事实索引："
    )
    return system_prompt, user_prompt


def strip_duplicate_heading(text: str, heading: str) -> str:
    """Remove redundant leading Markdown heading if the LLM repeats the section title."""
    cleaned = text.lstrip()
    title_core = heading.lstrip("#").strip()
    lines = cleaned.splitlines()
    if lines:
        first = lines[0].strip()
        if first.startswith("#") and (title_core in first or first.lstrip("#").strip() == title_core):
            return "\n".join(lines[1:]).lstrip("\r\n")
    return text.strip()


def build_section_specs(
    turns: list[TranscriptTurn],
    detail_level: Optional[str] = None,
    chunks: Optional[list[DialogueChunk]] = None,
    digests: Optional[list[str]] = None,
) -> list[SectionSpec]:
    """Construct the ordered multi-pass section specs tailored to meeting length and detail level."""
    level, profile = get_detail_profile(detail_level)
    lines = format_dialogue_lines(turns)
    full_dialogue = "\n".join(lines)
    roster = collect_speaker_roster(turns)
    roster_text = "\n".join(f"- {item}" for item in roster) if roster else "- （未识别到明确发言人）"

    use_chunked = bool(chunks and digests and len(chunks) > 1)
    if use_chunked and chunks and digests:
        global_context = (
            f"【全会议时段事实索引（共 {len(chunks)} 个时段）】\n"
            + "\n\n".join(
                f"### 时段 {c.index} [{c.start_ts} - {c.end_ts}]\n{d}"
                for c, d in zip(chunks, digests)
            )
        )
        time_span = f"{chunks[0].start_ts} ~ {chunks[-1].end_ts}"
    else:
        global_context = f"【整场会议完整带角色逐字稿】\n{full_dialogue}"
        first_ts = _extract_ts(lines[0]) if lines else "00:00:00"
        last_ts = _extract_ts(lines[-1]) if lines else "00:00:00"
        time_span = f"{first_ts} ~ {last_ts}"

    common_rules = (
        f"当前详略档位：{level}（{profile['label']}）。\n"
        "通用硬性原则：严格基于提供的会议记录事实输出，严禁虚构人名、数值、结论或未发生过的决议；"
        "若记录本身属于非正式业务讨论/测试/剧情对话，也需客观说明性质后按实际内容梳理细节；"
        "不要在开头重复输出我已给出的一级/二级章节大标题，直接输出本章节正文内容。"
    )

    specs: list[SectionSpec] = []

    # Pass 1: 会议概览与议题脉络
    specs.append(
        SectionSpec(
            key="overview",
            title="1. 会议概览与议题脉络",
            heading="## 1. 会议概览与议题脉络",
            system_prompt=(
                "你是一位资深会议纪要架构师。现在只需要专注撰写会议纪要的【第 1 章：会议概览与议题脉络】。\n"
                f"{common_rules}\n"
                "本章必须包含以下子项：\n"
                "- **会议基本信息**：会议主题/性质判断、时间跨度、参与角色总数与完整参会发言人清单；\n"
                "- **核心结论摘要**：用 3~6 条高信息密度要点总结整场会议最核心的结论、拍板结果或主线脉络；\n"
                "- **议题推进时间线**：按时间先后列出各主要议题/阶段的时间范围、触发背景与结果状态（已确认/待确认/存在分歧）。"
            ),
            user_prompt=(
                f"【时间跨度】{time_span}\n"
                f"【全部参会发言人名单（共 {len(roster)} 位）】\n{roster_text}\n\n"
                f"{global_context}\n\n"
                "请详细生成「1. 会议概览与议题脉络」的正文内容："
            ),
        )
    )

    # Pass 2: 议题深度拆解与需求细节（长会议按时段块逐段深挖，短会议单次全量深挖）
    topic_sys = (
        "你是一位资深产品与系统架构纪要专家。现在只需要专注撰写【议题深度拆解与需求细节】。\n"
        f"{common_rules}\n"
        f"细节深挖要求：{profile['depth_rule']}\n"
        "请对讨论到的每一个议题/需求点按以下维度充分展开（禁止一笔带过）：\n"
        "1. **背景与痛点/目标**：为什么要讨论该项、涉及什么业务场景；\n"
        "2. **核心规则与方案细节**：具体流程步骤、业务逻辑、权限/状态流转、字段/接口/数据口径、边界与例外处理；\n"
        "3. **讨论过程与分歧焦点**：各方曾提出过哪些不同方案或质疑，最终为何采纳/否决；\n"
        "4. **明确结论与依据时间点**：标明达成的口径或仍未拍板的悬念，并附关键 `[HH:MM:SS]` 时间锚点。"
    )

    if use_chunked and chunks:
        specs.append(
            SectionSpec(
                key="topics_header",
                title="2. 议题深度拆解与需求细节",
                heading="## 2. 议题深度拆解与需求细节",
                system_prompt="",
                user_prompt="",
                emit_heading_prefix=True,
            )
        )
        for chunk in chunks:
            specs.append(
                SectionSpec(
                    key=f"topics_chunk_{chunk.index}",
                    title=f"2.{chunk.index} 时段 {chunk.index}/{chunk.total} [{chunk.start_ts} - {chunk.end_ts}]",
                    heading=f"### 2.{chunk.index} 时段 {chunk.index}（{chunk.start_ts} ~ {chunk.end_ts}）议题与需求细节",
                    system_prompt=topic_sys,
                    user_prompt=(
                        f"【本时段原始逐字稿（第 {chunk.index}/{chunk.total} 段，{chunk.start_ts} ~ {chunk.end_ts}）】\n"
                        f"{chunk.text}\n\n"
                        "请基于以上本时段原始逐字稿，逐个议题深度拆解全部需求与讨论细节："
                    ),
                )
            )
    else:
        specs.append(
            SectionSpec(
                key="topics",
                title="2. 议题深度拆解与需求细节",
                heading="## 2. 议题深度拆解与需求细节",
                system_prompt=topic_sys,
                user_prompt=(
                    f"{global_context}\n\n"
                    "请逐个议题深度拆解整场会议的讨论内容、规则细节与决议："
                ),
            )
        )

    # Pass 3: 各发言人核心观点与诉求明细
    specs.append(
        SectionSpec(
            key="speakers",
            title="3. 各发言人核心观点与诉求明细",
            heading="## 3. 各发言人核心观点与诉求明细",
            system_prompt=(
                "你是一位严谨的会议分析专家。现在只需要专注撰写【第 3 章：各发言人核心观点与诉求明细】。\n"
                f"{common_rules}\n"
                f"发言人覆盖要求：{profile['speaker_rule']}\n"
                "针对每一位发言人，请清晰呈现：\n"
                "- **核心立场与关注点**；\n"
                "- **提出的具体需求/建议/规则细节**；\n"
                "- **表达的顾虑、质疑或反对意见**；\n"
                "- **明确承诺或需配合事项**（附对应 `[HH:MM:SS]` 时间点；若发言较少，也需客观写出其实际发言内容与时间点）。"
            ),
            user_prompt=(
                f"【必须覆盖的发言人名单（共 {len(roster)} 位）】\n{roster_text}\n\n"
                f"{global_context}\n\n"
                "请逐一输出每位发言人的观点与诉求明细："
            ),
        )
    )

    # Pass 4: 待办任务、风险与待确认清单
    specs.append(
        SectionSpec(
            key="actions_and_risks",
            title="4. 待办任务、风险与待确认清单",
            heading="## 4. 待办任务、风险与待确认清单",
            system_prompt=(
                "你是一位严谨的项目管理（PMO）纪要专家。现在只需要专注撰写【第 4 章：待办任务、风险与待确认清单】。\n"
                f"{common_rules}\n"
                "请输出以下两个子小节（均使用结构清晰的 Markdown 表格，若某项确实无记录则如实写“无明确记录”并补充潜在待核实点）：\n"
                "### 4.1 可执行待办任务清单（Action Items）\n"
                "| 序号 | 待办事项 | 具体执行要求与验收细节 | 责任人/角色 | 协作方 | 优先级/截止时间 | 依据时间点 |\n"
                "### 4.2 待澄清问题与风险遗留（Open Questions & Risks）\n"
                "| 序号 | 待澄清问题 / 风险点 | 影响范围与潜在后果 | 当前分歧或卡点 | 建议跟进人 | 依据时间点 |"
            ),
            user_prompt=(
                f"【全部参会发言人名单】\n{roster_text}\n\n"
                f"{global_context}\n\n"
                "请详细梳理本场会议的「4.1 可执行待办任务清单」与「4.2 待澄清问题与风险遗留」："
            ),
        )
    )

    return specs
