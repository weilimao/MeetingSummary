"""Role-aware sectioned meeting summarizer and interactive Q&A orchestrator."""

from __future__ import annotations

from dataclasses import asdict
import logging
from typing import AsyncIterator, Literal, Optional

from src.core.meeting_exporter import split_latest_summaries
from src.core.meeting_naming import (
    build_meeting_title_prompts,
    sanitize_generated_title,
)
from src.core.qa_history import (
    OptionalSequence,
    build_qa_chat_messages,
    build_qa_system_prompt,
    stream_llm_chat,
)

from src.core.incremental_summarizer import (
    INCREMENTAL_DELTA_SYSTEM_PROMPT,
    IncrementalPromptConfig,
    append_incremental_markdown,
    build_incremental_delta_prompts,
    extract_overlap_turns,
    format_incremental_segment,
    select_uncovered_turns,
    split_incremental_batches,
)
from src.core.summary_sections import (
    DialogueChunk,
    SectionSpec,
    build_chunk_digest_prompts,
    build_section_specs,
    get_detail_profile,
    split_dialogue_chunks,
    strip_duplicate_heading,
)
from src.shared.interfaces import LLMProvider, StorageRepo
from src.shared.models import MeetingSummary, TranscriptTurn

logger = logging.getLogger(__name__)

INCREMENTAL_SYSTEM_PROMPT = INCREMENTAL_DELTA_SYSTEM_PROMPT

QA_SYSTEM_PROMPT = """你是会中 AI 助手。请严格根据提供的带角色会议逐字稿回答用户提问，回答时明确指出是哪位发言人/角色在什么时候提出的观点；若逐字稿中未提及，请直接说明“会议记录中未提及”。"""


def create_llm_provider(profile_provider: str, profile_cfg) -> LLMProvider:
    """Factory creating OpenAI or Anthropic LLMProvider from profile config."""
    from src.adapters.llm_anthropic import AnthropicLLMProvider
    from src.adapters.llm_openai import OpenAILLMProvider

    if profile_provider == "anthropic":
        return AnthropicLLMProvider(profile_cfg)
    return OpenAILLMProvider(profile_cfg)


class _LeadingHeadingFilter:
    """Buffers only the first line of a streamed section to drop duplicate headings."""

    def __init__(self, heading: str) -> None:
        self._heading = heading
        self._resolved = False
        self._buf = ""

    def push(self, delta: str) -> str:
        if self._resolved:
            return delta
        self._buf += delta
        if "\n" not in self._buf:
            if len(self._buf) < 80 and self._buf.lstrip().startswith("#"):
                return ""
            if len(self._buf) < 4 and "#" in self._buf:
                return ""
            self._resolved = True
            out = self._buf
            self._buf = ""
            return out

        self._resolved = True
        out = strip_duplicate_heading(self._buf, self._heading)
        self._buf = ""
        return out

    def flush(self) -> str:
        if not self._buf:
            return ""
        out = strip_duplicate_heading(self._buf, self._heading)
        self._buf = ""
        self._resolved = True
        return out


class MeetingSummarizer:
    """Coordinates incremental summaries, multi-pass sectioned final minutes, and Q&A."""

    def __init__(
        self,
        llm: LLMProvider,
        repo: StorageRepo,
        default_detail_level: str = "detailed",
        incremental_config: Optional[IncrementalPromptConfig] = None,
    ) -> None:
        self._llm = llm
        self._repo = repo
        self._default_detail_level, _ = get_detail_profile(default_detail_level)
        self._inc_cfg = incremental_config or IncrementalPromptConfig()

    @property
    def llm_provider(self) -> LLMProvider:
        return self._llm

    def set_llm_provider(self, llm: LLMProvider) -> None:
        """Hot-swap active LLM provider when user switches OpenAI/Anthropic profile."""
        self._llm = llm

    def set_detail_level(self, detail_level: str) -> None:
        """Update default detail level for sectioned full summaries."""
        self._default_detail_level, _ = get_detail_profile(detail_level)

    def set_incremental_config(self, config: IncrementalPromptConfig) -> None:
        """Update bounded context & batch limits for incremental summarization."""
        self._inc_cfg = config

    @staticmethod
    def format_dialogue(turns: list[TranscriptTurn]) -> str:
        """Format ordered transcript turns into role-attributed dialogue lines."""
        return "\n".join(turn.format_for_llm() for turn in turns if turn.text.strip())

    def _require_turns(self, meeting_id: str) -> list[TranscriptTurn]:
        turns = self._repo.list_turns(meeting_id)
        if not turns or not any(t.text.strip() for t in turns):
            raise ValueError("No transcript turns available to summarize.")
        return turns

    async def generate_incremental(
        self,
        meeting_id: str,
        previous_summary: Optional[str] = None,
    ) -> MeetingSummary:
        """Summarize only newly added turns with bounded prior context and append deterministically."""
        turns = self._require_turns(meeting_id)
        non_empty_turns = [t for t in turns if t.text.strip()]
        latest_inc, covered_turn_ids = self._repo.get_latest_incremental_state(meeting_id)

        uncovered, prior_covered_ids = select_uncovered_turns(
            non_empty_turns, latest_inc, covered_turn_ids
        )
        if not uncovered and latest_inc is not None:
            return latest_inc

        base_markdown = (
            latest_inc.content_markdown
            if latest_inc is not None and latest_inc.content_markdown.strip()
            else (previous_summary or "").strip()
        )
        batches = split_incremental_batches(
            uncovered,
            max_batch_turns=self._inc_cfg.max_batch_turns,
            max_batch_chars=self._inc_cfg.max_batch_chars,
        )

        working_covered = list(prior_covered_ids)
        for batch in batches:
            overlap = extract_overlap_turns(
                non_empty_turns,
                batch,
                set(working_covered),
                self._inc_cfg.overlap_turns,
            )
            sys_p, usr_p = build_incremental_delta_prompts(
                batch=batch,
                all_turns=non_empty_turns,
                previous_markdown=base_markdown,
                overlap_turns=overlap,
                cfg=self._inc_cfg,
            )
            delta_body = await self._llm.complete(sys_p, usr_p)
            working_covered.extend(t.turn_id for t in batch)
            segment = format_incremental_segment(
                delta_body,
                batch=batch,
                cumulative_covered_count=len(working_covered),
            )
            base_markdown = append_incremental_markdown(base_markdown, segment)

        summary = MeetingSummary(
            meeting_id=meeting_id,
            is_incremental=True,
            content_markdown=base_markdown,
            model_used=self._llm.model_name,
            provider_used=self._llm.provider_name,
            turn_count_covered=len(working_covered),
        )
        self._repo.save_summary(summary, covered_turn_ids=working_covered)
        return summary

    async def _build_digests_if_needed(
        self,
        turns: list[TranscriptTurn],
        level: str,
        profile: dict,
    ) -> tuple[Optional[list[DialogueChunk]], Optional[list[str]]]:
        dialogue = self.format_dialogue(turns)
        if len(dialogue) <= profile["chunk_threshold"]:
            return None, None
        chunks = split_dialogue_chunks(turns, profile["chunk_size"])
        if len(chunks) <= 1:
            return None, None
        digests: list[str] = []
        for chunk in chunks:
            sys_p, usr_p = build_chunk_digest_prompts(chunk, level)
            digests.append(await self._llm.complete(sys_p, usr_p))
        return chunks, digests

    async def generate_final(
        self,
        meeting_id: str,
        detail_level: Optional[str] = None,
    ) -> MeetingSummary:
        """Produce and persist comprehensive sectioned post-meeting minutes."""
        turns = self._require_turns(meeting_id)
        level, profile = get_detail_profile(detail_level or self._default_detail_level)
        chunks, digests = await self._build_digests_if_needed(turns, level, profile)
        specs = build_section_specs(turns, detail_level=level, chunks=chunks, digests=digests)

        parts: list[str] = []
        for spec in specs:
            if not spec.system_prompt:
                parts.append(spec.heading)
                continue
            raw_body = await self._llm.complete(spec.system_prompt, spec.user_prompt)
            body = strip_duplicate_heading(raw_body, spec.heading)
            parts.append(f"{spec.heading}\n\n{body}" if body else spec.heading)

        full_text = "\n\n".join(parts).strip()
        summary = MeetingSummary(
            meeting_id=meeting_id,
            is_incremental=False,
            content_markdown=full_text,
            model_used=self._llm.model_name,
            provider_used=self._llm.provider_name,
            turn_count_covered=len(turns),
        )
        self._repo.save_summary(summary)
        return summary

    async def stream_final_sections(
        self,
        meeting_id: str,
        detail_level: Optional[str] = None,
    ) -> AsyncIterator[dict]:
        """Stream section-by-section summary progress and text deltas, persisting once complete."""
        turns = self._require_turns(meeting_id)
        level, profile = get_detail_profile(detail_level or self._default_detail_level)
        dialogue = self.format_dialogue(turns)

        chunks: Optional[list[DialogueChunk]] = None
        digests: Optional[list[str]] = None
        if len(dialogue) > profile["chunk_threshold"]:
            candidate_chunks = split_dialogue_chunks(turns, profile["chunk_size"])
            if len(candidate_chunks) > 1:
                chunks = candidate_chunks
                digests = []
                for chunk in chunks:
                    yield {
                        "event": "status",
                        "message": (
                            f"逐字稿共 {len(dialogue)} 字，正在分段提炼时段细节 "
                            f"({chunk.index}/{chunk.total}: {chunk.start_ts}~{chunk.end_ts})..."
                        ),
                    }
                    sys_p, usr_p = build_chunk_digest_prompts(chunk, level)
                    digests.append(await self._llm.complete(sys_p, usr_p))

        specs: list[SectionSpec] = build_section_specs(
            turns,
            detail_level=level,
            chunks=chunks,
            digests=digests,
        )
        llm_total = sum(1 for spec in specs if spec.system_prompt)
        llm_idx = 0
        full_parts: list[str] = []

        for spec in specs:
            prefix = "\n\n" if full_parts else ""
            if not spec.system_prompt:
                block = f"{spec.heading}"
                full_parts.append(block)
                yield {"event": "delta", "delta": f"{prefix}{block}"}
                continue

            llm_idx += 1
            yield {
                "event": "section_start",
                "index": llm_idx,
                "total": llm_total,
                "key": spec.key,
                "title": spec.title,
                "heading": spec.heading,
            }
            header_chunk = f"{prefix}{spec.heading}\n\n"
            yield {"event": "delta", "delta": header_chunk}

            body_parts: list[str] = []
            heading_filter = _LeadingHeadingFilter(spec.heading)
            async for delta in self._llm.stream_complete(spec.system_prompt, spec.user_prompt):
                filtered = heading_filter.push(delta)
                if filtered:
                    body_parts.append(filtered)
                    yield {"event": "delta", "delta": filtered}
            tail = heading_filter.flush()
            if tail:
                body_parts.append(tail)
                yield {"event": "delta", "delta": tail}

            body_text = "".join(body_parts).strip()
            full_parts.append(f"{spec.heading}\n\n{body_text}" if body_text else spec.heading)

        full_text = "\n\n".join(full_parts).strip()
        summary = MeetingSummary(
            meeting_id=meeting_id,
            is_incremental=False,
            content_markdown=full_text,
            model_used=self._llm.model_name,
            provider_used=self._llm.provider_name,
            turn_count_covered=len(turns),
        )
        self._repo.save_summary(summary)
        yield {"event": "done", "summary": asdict(summary)}

    async def stream_final(
        self,
        meeting_id: str,
        detail_level: Optional[str] = None,
    ) -> AsyncIterator[str]:
        """Stream raw Markdown deltas across all sections and persist once complete."""
        async for evt in self.stream_final_sections(meeting_id, detail_level=detail_level):
            if evt.get("event") == "delta" and evt.get("delta"):
                yield str(evt["delta"])

    async def stream_qa(
        self,
        meeting_id: str,
        question: str,
        source_kind: Literal["turns", "final", "incremental"] = "turns",
        history: OptionalSequence = None,
    ) -> AsyncIterator[str]:
        """Answer single-turn or follow-up user questions grounded in transcripts or a summary."""
        cleaned_q = question.strip()
        if not cleaned_q:
            raise ValueError("Question must not be empty.")
        if source_kind in ("final", "incremental"):
            latest_final, latest_inc = split_latest_summaries(self._repo.list_summaries(meeting_id))
            chosen = latest_final if source_kind == "final" else latest_inc
            if chosen is None or not chosen.content_markdown.strip():
                label = "完整会议纪要" if source_kind == "final" else "实时增量纪要"
                raise ValueError(f"当前会议尚未生成{label}。")
            heading = "【完整会议纪要】" if source_kind == "final" else "【实时增量纪要】"
            context_block = f"{heading}\n{chosen.content_markdown.strip()}"
        else:
            turns = self._repo.list_turns(meeting_id)
            dialogue = self.format_dialogue(turns) if turns else "(暂无会议发言记录)"
            context_block = f"【会议逐字稿】\n{dialogue}"

        messages = build_qa_chat_messages(context_block, cleaned_q, history=history)
        system_prompt = build_qa_system_prompt(QA_SYSTEM_PROMPT, has_history=len(messages) > 1)
        async for delta in stream_llm_chat(self._llm, system_prompt, messages):
            yield delta

    async def generate_meeting_title(self, meeting_id: str) -> str:
        """Generate a concise descriptive title grounded in meeting summaries or transcripts."""
        turns = self._repo.list_turns(meeting_id)
        non_empty_turns = [t for t in turns if t.text.strip()]
        latest_final, latest_inc = split_latest_summaries(self._repo.list_summaries(meeting_id))
        summary_source = ""
        if latest_final is not None and latest_final.content_markdown.strip():
            summary_source = latest_final.content_markdown
        elif latest_inc is not None and latest_inc.content_markdown.strip():
            summary_source = latest_inc.content_markdown

        if not summary_source and not non_empty_turns:
            raise ValueError("No meeting content available to generate title.")

        sys_p, usr_p = build_meeting_title_prompts(
            non_empty_turns,
            summary_markdown=summary_source or None,
        )
        raw_title = await self._llm.complete(sys_p, usr_p)
        return sanitize_generated_title(raw_title)
