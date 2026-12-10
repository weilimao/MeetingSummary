"""Multi-turn Q&A history sanitization, clipping, and LLM chat dispatch helpers."""

from __future__ import annotations

from typing import Any, AsyncIterator, Iterable, Mapping, Sequence

from src.shared.interfaces import LLMProvider

OptionalSequence = Sequence[Any] | Iterable[Any] | None

DEFAULT_MAX_QA_HISTORY_ROUNDS = 8
DEFAULT_MAX_QA_HISTORY_CHARS = 12000

FOLLOWUP_SYSTEM_ADDENDUM = (
    "\n若提供了历史问答对话，请结合上下文准确理解指代与追问意图，"
    "并始终以最新提供的会议内容作为事实依据；未提及的内容请直接说明。"
)


def _extract_role_and_content(item: Any) -> tuple[str, str]:
    if isinstance(item, Mapping):
        role = str(item.get("role", "") or "").strip().lower()
        content = str(item.get("content", "") or "").strip()
        return role, content
    role = str(getattr(item, "role", "") or "").strip().lower()
    content = str(getattr(item, "content", "") or "").strip()
    return role, content


def _truncate_text_tail_safe(text: str, max_chars: int) -> str:
    if max_chars <= 0:
        return ""
    if len(text) <= max_chars:
        return text
    suffix = "...(已截断)"
    if max_chars <= len(suffix):
        return text[:max_chars]
    return f"{text[: max_chars - len(suffix)].rstrip()}{suffix}"


def sanitize_qa_history(
    history: OptionalSequence,
    max_rounds: int = DEFAULT_MAX_QA_HISTORY_ROUNDS,
    max_chars: int = DEFAULT_MAX_QA_HISTORY_CHARS,
) -> list[dict[str, str]]:
    """Normalize raw Q&A history into bounded alternating (user, assistant) pairs.

    - Only accepts 'user' and 'assistant' roles to prevent system prompt injection.
    - Discards empty messages, merges consecutive messages with the same role,
      drops any trailing unanswered 'user' turn, and retains the most recent rounds
      within both `max_rounds` and `max_chars` budgets.
    """
    if not history:
        return []

    normalized: list[dict[str, str]] = []
    for raw_item in history:
        role, content = _extract_role_and_content(raw_item)
        if role not in ("user", "assistant") or not content:
            continue
        if not normalized:
            if role == "assistant":
                # Anthropic/OpenAI multi-turn history must start with a user message.
                continue
            normalized.append({"role": role, "content": content})
            continue
        if normalized[-1]["role"] == role:
            normalized[-1]["content"] = f"{normalized[-1]['content']}\n\n{content}"
        else:
            normalized.append({"role": role, "content": content})

    # Drop dangling user turn without an assistant reply so pairs remain complete.
    if normalized and normalized[-1]["role"] == "user":
        normalized.pop()

    if not normalized:
        return []

    pairs: list[tuple[dict[str, str], dict[str, str]]] = [
        (normalized[i], normalized[i + 1]) for i in range(0, len(normalized) - 1, 2)
    ]
    if max_rounds > 0 and len(pairs) > max_rounds:
        pairs = pairs[-max_rounds:]

    if max_chars <= 0:
        return []

    selected_pairs: list[tuple[dict[str, str], dict[str, str]]] = []
    total_chars = 0
    for u_msg, a_msg in reversed(pairs):
        pair_chars = len(u_msg["content"]) + len(a_msg["content"])
        if total_chars + pair_chars <= max_chars:
            selected_pairs.append((u_msg, a_msg))
            total_chars += pair_chars
        elif not selected_pairs:
            # Keep at least the latest turn by trimming the assistant reply to budget.
            u_text = _truncate_text_tail_safe(u_msg["content"], max_chars // 2)
            remaining = max(0, max_chars - len(u_text))
            a_text = _truncate_text_tail_safe(a_msg["content"], remaining)
            if u_text and a_text:
                selected_pairs.append(
                    (
                        {"role": "user", "content": u_text},
                        {"role": "assistant", "content": a_text},
                    )
                )
            break
        else:
            break

    selected_pairs.reverse()
    result: list[dict[str, str]] = []
    for u_msg, a_msg in selected_pairs:
        result.append(u_msg)
        result.append(a_msg)
    return result


def build_qa_chat_messages(
    context_block: str,
    question: str,
    history: OptionalSequence = None,
    max_rounds: int = DEFAULT_MAX_QA_HISTORY_ROUNDS,
    max_chars: int = DEFAULT_MAX_QA_HISTORY_CHARS,
) -> list[dict[str, str]]:
    """Build LLM chat messages injecting fresh meeting context into the first user turn."""
    cleaned_q = question.strip()
    if not cleaned_q:
        raise ValueError("提问内容不能为空。")

    clean_history = sanitize_qa_history(history, max_rounds=max_rounds, max_chars=max_chars)
    if not clean_history:
        return [
            {
                "role": "user",
                "content": f"{context_block}\n\n【用户提问】\n{cleaned_q}",
            }
        ]

    messages: list[dict[str, str]] = [
        {
            "role": "user",
            "content": f"{context_block}\n\n【用户提问】\n{clean_history[0]['content']}",
        }
    ]
    messages.extend(clean_history[1:])
    messages.append({"role": "user", "content": f"【用户追问】\n{cleaned_q}"})
    return messages


def build_qa_system_prompt(base_prompt: str, has_history: bool) -> str:
    """Append multi-turn follow-up guidance when conversation history is present."""
    if not has_history:
        return base_prompt
    return f"{base_prompt}{FOLLOWUP_SYSTEM_ADDENDUM}"


def _flatten_messages_for_fallback(messages: list[dict[str, str]]) -> str:
    """Flatten multi-turn messages for providers that only implement stream_complete."""
    if len(messages) == 1:
        return messages[0]["content"]

    parts = [messages[0]["content"]]
    if len(messages) > 2:
        parts.append("【历史追问上下文】")
        for msg in messages[1:-1]:
            speaker = "AI 回答" if msg["role"] == "assistant" else "用户追问"
            parts.append(f"{speaker}：{msg['content']}")
    parts.append(messages[-1]["content"])
    return "\n\n".join(parts)


async def stream_llm_chat(
    llm: LLMProvider,
    system_prompt: str,
    messages: list[dict[str, str]],
) -> AsyncIterator[str]:
    """Dispatch multi-turn chat to `llm.stream_chat`, falling back to `stream_complete`."""
    stream_chat_fn = getattr(llm, "stream_chat", None)
    if len(messages) > 1 and callable(stream_chat_fn):
        async for delta in stream_chat_fn(system_prompt, messages):
            yield delta
        return

    prompt = _flatten_messages_for_fallback(messages)
    async for delta in llm.stream_complete(system_prompt, prompt):
        yield delta
