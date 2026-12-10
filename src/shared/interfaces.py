"""Abstract protocols enabling dependency injection and adapter swapping."""

from __future__ import annotations

from typing import AsyncIterator, Callable, Optional, Protocol
import numpy as np

from src.shared.models import (
    AudioChunk,
    MeetingSession,
    MeetingSummary,
    SpeakerProfile,
    TranscriptTurn,
)


class AudioSource(Protocol):
    """Captures 16kHz mono float32 chunks and emits them to a callback."""

    def start(self, on_chunk: Callable[[AudioChunk], None]) -> None: ...

    def stop(self) -> None: ...


class ASREngine(Protocol):
    """Transcribes a 16kHz mono float32 speech segment into text."""

    def transcribe(self, samples: np.ndarray, sample_rate: int) -> str: ...


class SpeakerEmbeddingEngine(Protocol):
    """Extracts L2-normalized speaker embedding vectors from 16kHz mono audio."""

    def extract_embedding(self, samples: np.ndarray, sample_rate: int) -> Optional[np.ndarray]: ...


class LLMProvider(Protocol):
    """Unified interface for OpenAI-format and Anthropic-format LLM backends."""

    @property
    def provider_name(self) -> str: ...

    @property
    def model_name(self) -> str: ...

    async def complete(self, system_prompt: str, user_prompt: str) -> str: ...

    async def stream_complete(self, system_prompt: str, user_prompt: str) -> AsyncIterator[str]: ...


class StorageRepo(Protocol):
    """Persistence contract for meetings, transcripts, summaries, and voiceprints."""

    def initialize(self) -> None: ...

    def create_meeting(self, session: MeetingSession) -> None: ...

    def update_meeting_status(self, meeting_id: str, status: str, ended_at: Optional[str] = None) -> None: ...

    def update_meeting_title(self, meeting_id: str, title: str) -> bool: ...

    def close_stale_running_meetings(self, ended_at: str) -> list[MeetingSession]: ...

    def get_meeting(self, meeting_id: str) -> Optional[MeetingSession]: ...

    def list_meetings(self, limit: int = 50) -> list[MeetingSession]: ...

    def get_meeting_stats(self, meeting_ids: list[str]) -> dict[str, dict[str, int]]: ...

    def save_turn(self, turn: TranscriptTurn) -> None: ...

    def list_turns(self, meeting_id: str) -> list[TranscriptTurn]: ...

    def update_turns_speaker(
        self, meeting_id: str, speaker_id: str, new_name: str, new_role: str
    ) -> int: ...

    def merge_turns_speaker(
        self,
        meeting_id: str,
        from_speaker_id: str,
        to_speaker_id: str,
        new_name: str,
        new_role: str,
    ) -> int: ...

    def save_summary(
        self, summary: MeetingSummary, covered_turn_ids: Optional[list[str]] = None
    ) -> None: ...

    def list_summaries(self, meeting_id: str) -> list[MeetingSummary]: ...

    def get_latest_incremental_state(
        self, meeting_id: str
    ) -> tuple[Optional[MeetingSummary], list[str]]: ...

    def upsert_voiceprint(self, profile: SpeakerProfile) -> None: ...

    def list_voiceprints(self) -> list[SpeakerProfile]: ...

    def delete_voiceprint(self, speaker_id: str) -> bool: ...

    def close(self) -> None: ...


class ReleaseSource(Protocol):
    """Fetches the latest published application release (GitHub Releases in production)."""

    async def fetch_latest(self) -> dict: ...
