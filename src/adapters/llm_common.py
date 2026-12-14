"""Shared helpers for normalizing LLM model-listing endpoints and payloads."""

from __future__ import annotations


def normalize_models_endpoint(base_url: str, *, strip_suffix: str) -> str:
    """Resolve the /models endpoint URL from a configured provider base_url."""
    cleaned = base_url.strip().rstrip("/")
    if not cleaned:
        raise ValueError("Base URL 不能为空")
    if cleaned.endswith("/models"):
        return cleaned
    if strip_suffix and cleaned.endswith(strip_suffix):
        return f"{cleaned[: -len(strip_suffix)]}/models"
    if cleaned.endswith("/v1"):
        return f"{cleaned}/models"
    return f"{cleaned}/v1/models"


def extract_model_ids(payload: object) -> list[str]:
    """Extract deduplicated non-empty model IDs from OpenAI/Anthropic/compatible payloads."""
    raw_items: list[object] = []
    if isinstance(payload, dict):
        if isinstance(payload.get("data"), list):
            raw_items = payload["data"]
        elif isinstance(payload.get("models"), list):
            raw_items = payload["models"]
    elif isinstance(payload, list):
        raw_items = payload

    seen: set[str] = set()
    result: list[str] = []
    for item in raw_items:
        model_id = ""
        if isinstance(item, str):
            model_id = item.strip()
        elif isinstance(item, dict):
            raw_val = item.get("id") or item.get("model") or item.get("name") or ""
            model_id = str(raw_val).strip()
        if model_id and model_id not in seen:
            seen.add(model_id)
            result.append(model_id)
    return result
