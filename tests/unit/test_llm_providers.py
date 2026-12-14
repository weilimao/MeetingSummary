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


@pytest.mark.asyncio
async def test_openai_and_anthropic_stream_chat_multi_turn() -> None:
    """Verify multi-turn stream_chat sends structured message arrays for both providers."""
    openai_bodies: list[dict] = []
    anthropic_bodies: list[dict] = []

    def openai_handler(request: httpx.Request) -> httpx.Response:
        openai_bodies.append(json.loads(request.content.decode("utf-8")))
        sse = 'data: {"choices":[{"delta":{"content":"追问回复"}}]}\n\ndata: [DONE]\n\n'.encode("utf-8")
        return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})

    def anthropic_handler(request: httpx.Request) -> httpx.Response:
        anthropic_bodies.append(json.loads(request.content.decode("utf-8")))
        sse = (
            'data: {"type":"content_block_delta","delta":{"type":"text_delta","text":"Claude追问"}}\n\n'
            'data: {"type":"message_stop"}\n\n'
        ).encode("utf-8")
        return httpx.Response(200, content=sse, headers={"content-type": "text/event-stream"})

    history_messages = [
        {"role": "user", "content": "第一个问题"},
        {"role": "assistant", "content": "第一次回答"},
        {"role": "user", "content": "第二个追问"},
    ]

    openai_provider = OpenAILLMProvider(
        LLMProfileConfig(
            provider="openai",
            base_url="https://api.example.com/v1",
            api_key="sk-test-openai",
            model="gpt-4o-mini",
        ),
        transport=httpx.MockTransport(openai_handler),
    )
    oa_chunks = [c async for c in openai_provider.stream_chat("sys-chat", history_messages)]
    assert "".join(oa_chunks) == "追问回复"
    assert openai_bodies[0]["messages"] == [
        {"role": "system", "content": "sys-chat"},
        {"role": "user", "content": "第一个问题"},
        {"role": "assistant", "content": "第一次回答"},
        {"role": "user", "content": "第二个追问"},
    ]

    anthropic_provider = AnthropicLLMProvider(
        LLMProfileConfig(
            provider="anthropic",
            base_url="https://api.anthropic.com",
            api_key="sk-ant-test",
            model="claude-3-5-sonnet-latest",
        ),
        transport=httpx.MockTransport(anthropic_handler),
    )
    ant_chunks = [
        c
        async for c in anthropic_provider.stream_chat(
            "sys-ant",
            [*history_messages, {"role": "system", "content": "should-filter"}],
        )
    ]
    assert "".join(ant_chunks) == "Claude追问"
    assert anthropic_bodies[0]["system"] == "sys-ant"
    assert anthropic_bodies[0]["messages"] == history_messages


@pytest.mark.asyncio
async def test_openai_list_models_endpoints_and_dedup() -> None:
    """Verify OpenAI list_models normalizes base_url, handles 404 fallback, and deduplicates IDs."""
    requested_urls: list[str] = []
    auth_headers: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        requested_urls.append(url)
        auth_headers.append(request.headers.get("authorization", ""))
        if url == "https://proxy.example.com/route/v1/models":
            return httpx.Response(404, json={"error": {"message": "not found"}})
        return httpx.Response(
            200,
            json={
                "object": "list",
                "data": [
                    {"id": "gpt-4o-mini"},
                    {"id": "gpt-4o"},
                    {"id": "gpt-4o-mini"},
                    {"id": " "},
                ],
            },
        )

    p_standard = OpenAILLMProvider(
        LLMProfileConfig(
            provider="openai",
            base_url="https://api.example.com/v1/chat/completions",
            api_key="sk-models",
            model="gpt-4o-mini",
        ),
        transport=httpx.MockTransport(handler),
    )
    models = await p_standard.list_models()
    assert models == ["gpt-4o-mini", "gpt-4o"]
    assert requested_urls[0] == "https://api.example.com/v1/models"
    assert auth_headers[0] == "Bearer sk-models"

    p_fallback = OpenAILLMProvider(
        LLMProfileConfig(
            provider="openai",
            base_url="https://proxy.example.com/route",
            api_key="",
            model="",
        ),
        transport=httpx.MockTransport(handler),
    )
    fallback_models = await p_fallback.list_models()
    assert fallback_models == ["gpt-4o-mini", "gpt-4o"]
    assert requested_urls[1:] == [
        "https://proxy.example.com/route/v1/models",
        "https://proxy.example.com/route/models",
    ]
    assert auth_headers[1] == ""


@pytest.mark.asyncio
async def test_anthropic_list_models_pagination_and_params_fallback() -> None:
    """Verify Anthropic list_models sends headers, follows pagination, and retries without params on 400."""
    captured: list[tuple[str, str]] = []

    def paged_handler(request: httpx.Request) -> httpx.Response:
        captured.append((str(request.url), request.headers.get("x-api-key", "")))
        if "after_id=claude-1" in str(request.url):
            return httpx.Response(
                200,
                json={"data": [{"id": "claude-2"}], "has_more": False},
            )
        return httpx.Response(
            200,
            json={
                "data": [{"id": "claude-1"}],
                "has_more": True,
                "last_id": "claude-1",
            },
        )

    provider = AnthropicLLMProvider(
        LLMProfileConfig(
            provider="anthropic",
            base_url="https://api.anthropic.com",
            api_key="sk-ant-key",
            model="claude-3-5-sonnet-latest",
        ),
        transport=httpx.MockTransport(paged_handler),
    )
    models = await provider.list_models()
    assert models == ["claude-1", "claude-2"]
    assert captured[0] == ("https://api.anthropic.com/v1/models?limit=1000", "sk-ant-key")
    assert "after_id=claude-1" in captured[1][0]

    def strict_proxy_handler(request: httpx.Request) -> httpx.Response:
        if request.url.query:
            return httpx.Response(400, json={"error": "query unsupported"})
        return httpx.Response(200, json={"models": [{"id": "claude-proxy-1"}]})

    proxy_provider = AnthropicLLMProvider(
        LLMProfileConfig(
            provider="anthropic",
            base_url="https://claude-proxy.local/v1/messages",
            api_key="sk-proxy",
            model="",
        ),
        transport=httpx.MockTransport(strict_proxy_handler),
    )
    assert await proxy_provider.list_models() == ["claude-proxy-1"]
