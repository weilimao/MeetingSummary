"""Unit tests for OpenAI and Anthropic LLM protocol adapters using MockTransport."""

from __future__ import annotations

import json
import httpx
import pytest

from src.adapters.llm_anthropic import ANTHROPIC_VERSION, AnthropicLLMProvider
from src.adapters.llm_openai import OpenAILLMProvider
from src.shared.config import LLMProfileConfig


@pytest.mark.asyncio
async def test_openai_payload_and_stream() -> None:
    """Verify OpenAI /v1/chat/completions headers, body, non-stream and SSE stream parsing."""
    captured_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        body = json.loads(request.content.decode("utf-8"))
        if body.get("stream"):
            sse = (
                'data: {"choices":[{"delta":{"content":"第一段"}}]}\n\n'
                'data: {"choices":[{"delta":{"content":"内容"}}]}\n\n'
                "data: [DONE]\n\n"
            ).encode("utf-8")
            return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"choices": [{"message": {"content": "完整纪要"}}]})

    profile = LLMProfileConfig(
        provider="openai",
        base_url="https://api.example.com/v1",
        api_key="sk-test-openai",
        model="gpt-4o-mini",
    )
    provider = OpenAILLMProvider(profile, transport=httpx.MockTransport(handler))

    out = await provider.complete("sys", "usr")
    assert out == "完整纪要"
    assert str(captured_requests[0].url) == "https://api.example.com/v1/chat/completions"
    assert captured_requests[0].headers["authorization"] == "Bearer sk-test-openai"

    chunks = [part async for part in provider.stream_complete("sys", "usr")]
    assert "".join(chunks) == "第一段内容"


@pytest.mark.asyncio
async def test_anthropic_payload_and_stream() -> None:
    """Verify Anthropic /v1/messages headers, body, non-stream and SSE stream parsing."""
    captured_requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        body = json.loads(request.content.decode("utf-8"))
        if body.get("stream"):
            sse = (
                'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Claude"}}\n\n'
                'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"回复"}}\n\n'
                'data: {"type":"message_stop"}\n\n'
            ).encode("utf-8")
            return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})
        return httpx.Response(200, json={"content": [{"type": "text", "text": "Anthropic纪要"}]})

    profile = LLMProfileConfig(
        provider="anthropic",
        base_url="https://api.anthropic.com",
        api_key="sk-ant-test",
        model="claude-3-5-sonnet-latest",
    )
    provider = AnthropicLLMProvider(profile, transport=httpx.MockTransport(handler))

    out = await provider.complete("sys-prompt", "user-prompt")
    assert out == "Anthropic纪要"
    assert str(captured_requests[0].url) == "https://api.anthropic.com/v1/messages"
    assert captured_requests[0].headers["x-api-key"] == "sk-ant-test"
    assert captured_requests[0].headers["anthropic-version"] == ANTHROPIC_VERSION

    chunks = [part async for part in provider.stream_complete("sys-prompt", "user-prompt")]
    assert "".join(chunks) == "Claude回复"
