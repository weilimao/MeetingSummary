"""Shared Pydantic request schemas for multi-turn Q&A endpoints."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field


class QaHistoryTurn(BaseModel):
    """Single historical user or assistant message passed for follow-up Q&A."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=20000)
