"""Anthropic-format Messages API adapter supporting Claude & compatible gateways."""

from __future__ import annotations

import json
import logging
from typing import AsyncIterator, Optional
import httpx

from src.shared.config import LLMProfileConfig

logger = logging.getLogger(__name__)

ANTHROPIC_VERSION = "2023-06-01"


def _normalize_anthropic_endpoint(base_url: str) -> str:
    cleaned = base_url.rstrip("/")
    if cleaned.endswith("/messages"):
        return cleaned
    if cleaned.endswith("/v1"):
        return f"{cleaned}/messages"
    return f"{cleaned}/v1/messages"


class AnthropicLLMProvider:
    """Async adapter for Anthropic /v1/messages endpoints."""

    def __init__(
        self,
        profile: LLMProfileConfig,
        timeout_seconds: float = 120.0,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self._profile = profile
        self._timeout = timeout_seconds
        self._transport = transport

    @property
    def provider_name(self) -> str:
        return "anthropic"

    @property
    def model_name(self) -> str:
        return self._profile.model

    def _headers(self) -> dict[str, str]:
        api_key = self._profile.api_key.strip()
        if not api_key:
            raise ValueError("Anthropic API key is empty. Please configure api_key first.")
        return {
            "x-api-key": api_key,
            "anthropic-version": ANTHROPIC_VERSION,
            "Content-Type": "application/json",
        }

    def _build_payload(self, system_prompt: str, user_prompt: str, stream: bool) -> dict:
        return self._build_chat_payload(
            system_prompt=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
            stream=stream,
        )

    def _build_chat_payload(
        self,
        system_prompt: str,
        messages: list[dict[str, str]],
        stream: bool,
    ) -> dict:
        normalized_messages = [
            {"role": str(m["role"]), "content": str(m["content"])}
            for m in messages
            if str(m.get("role", "")) in ("user", "assistant")
            and str(m.get("content", "")).strip()
        ]
        return {
            "model": self._profile.model,
            "system": system_prompt,
            "max_tokens": self._profile.max_tokens,
            "temperature": self._profile.temperature,
            "stream": stream,
            "messages": normalized_messages,
        }

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        """Execute a non-streaming Anthropic Messages API request."""
        url = _normalize_anthropic_endpoint(self._profile.base_url)
        payload = self._build_payload(system_prompt, user_prompt, stream=False)

        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            resp = await client.post(url, headers=self._headers(), json=payload)
            resp.raise_for_status()
            data = resp.json()

        blocks = data.get("content") or []
        parts = [
            str(block.get("text", ""))
            for block in blocks
            if isinstance(block, dict) and block.get("type") == "text"
        ]
        return "".join(parts).strip()

    async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        """Yield incremental text deltas from an Anthropic Messages SSE stream."""
        async for delta in self.stream_chat(
            system_prompt,
            [{"role": "user", "content": user_prompt}],
        ):
            yield delta

    async def stream_chat(
        self,
        system_prompt: str,
        messages: list[dict[str, str]],
    ) -> AsyncIterator[str]:
        """Yield incremental text deltas from a multi-turn Anthropic Messages SSE stream."""
        url = _normalize_anthropic_endpoint(self._profile.base_url)
        payload = self._build_chat_payload(system_prompt, messages, stream=True)

        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            async with client.stream("POST", url, headers=self._headers(), json=payload) as resp:
                resp.raise_for_status()
                async for line in resp.aiter_lines():
                    trimmed = line.strip()
                    if not trimmed or not trimmed.startswith("data:"):
                        continue
                    data_str = trimmed[5:].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        evt = json.loads(data_str)
                    except json.JSONDecodeError:
                        logger.warning("Skipping malformed Anthropic SSE line: %s", trimmed)
                        continue
                    if evt.get("type") == "content_block_delta":
                        delta = evt.get("delta") or {}
                        if delta.get("type") == "text_delta" and delta.get("text"):
                            yield str(delta["text"])
                    elif evt.get("type") == "message_stop":
                        break
