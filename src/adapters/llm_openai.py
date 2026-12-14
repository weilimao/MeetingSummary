"""OpenAI-format Chat Completions adapter supporting standard & compatible gateways."""

from __future__ import annotations

import json
import logging
from typing import AsyncIterator, Optional
import httpx

from src.adapters.llm_common import extract_model_ids, normalize_models_endpoint
from src.shared.config import LLMProfileConfig

logger = logging.getLogger(__name__)


def _normalize_openai_endpoint(base_url: str) -> str:
    cleaned = base_url.rstrip("/")
    if cleaned.endswith("/chat/completions"):
        return cleaned
    if cleaned.endswith("/v1"):
        return f"{cleaned}/chat/completions"
    return f"{cleaned}/v1/chat/completions"


class OpenAILLMProvider:
    """Async adapter for OpenAI-compatible /v1/chat/completions endpoints."""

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
        return "openai"

    @property
    def model_name(self) -> str:
        return self._profile.model

    def _headers(self) -> dict[str, str]:
        api_key = self._profile.api_key.strip()
        if not api_key:
            raise ValueError("OpenAI API key is empty. Please configure api_key first.")
        return {
            "Authorization": f"Bearer {api_key}",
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
            if str(m.get("content", "")).strip()
        ]
        return {
            "model": self._profile.model,
            "temperature": self._profile.temperature,
            "max_tokens": self._profile.max_tokens,
            "stream": stream,
            "messages": [
                {"role": "system", "content": system_prompt},
                *normalized_messages,
            ],
        }

    async def list_models(self) -> list[str]:
        """Fetch available model IDs from an OpenAI-compatible /models endpoint."""
        url = normalize_models_endpoint(
            self._profile.base_url, strip_suffix="/chat/completions"
        )
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key := self._profile.api_key.strip():
            headers["Authorization"] = f"Bearer {api_key}"

        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            resp = await client.get(url, headers=headers)
            cleaned = self._profile.base_url.strip().rstrip("/")
            if resp.status_code == 404 and not cleaned.endswith(
                ("/models", "/v1", "/chat/completions")
            ):
                resp = await client.get(f"{cleaned}/models", headers=headers)
            resp.raise_for_status()
            payload = resp.json()

        return extract_model_ids(payload)

    async def complete(self, system_prompt: str, user_prompt: str) -> str:
        """Execute a non-streaming chat completion request."""
        url = _normalize_openai_endpoint(self._profile.base_url)
        payload = self._build_payload(system_prompt, user_prompt, stream=False)

        async with httpx.AsyncClient(timeout=self._timeout, transport=self._transport) as client:
            resp = await client.post(url, headers=self._headers(), json=payload)
            resp.raise_for_status()
            data = resp.json()

        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"OpenAI response contained no choices: {data}")
        message = choices[0].get("message") or {}
        return str(message.get("content", "")).strip()

    async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]:
        """Yield incremental text deltas from an OpenAI SSE chat completion stream."""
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
        """Yield incremental text deltas from a multi-turn OpenAI SSE chat stream."""
        url = _normalize_openai_endpoint(self._profile.base_url)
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
                        chunk = json.loads(data_str)
                    except json.JSONDecodeError:
                        logger.warning("Skipping malformed OpenAI SSE line: %s", trimmed)
                        continue
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    text = delta.get("content")
                    if text:
                        yield str(text)
