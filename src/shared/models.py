"""Core domain models shared across audio, ASR, speaker diarization, LLM, and API layers."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Optional
import numpy as np


class AudioChannel(str, Enum):
    """Logical source channel of captured audio."""

    LOCAL_MIC = "local_mic"
    REMOTE_LOOPBACK = "remote_loopback"


class MeetingStatus(str, Enum):
    """Lifecycle status of a captured meeting session."""

    IDLE = "idle"
    RUNNING = "running"
    STOPPING = "stopping"
    ENDED = "ended"


@dataclass(slots=True)
class AudioChunk:
    """Raw 16kHz mono float32 audio frame from a capture device."""

    channel: AudioChannel
    samples: np.ndarray
    sample_rate: int
    timestamp_ms: int
    rms_energy: float


@dataclass(slots=True)
class SpeechSegment:
    """Complete voiced utterance segmented by VAD."""

    segment_id: str
    channel: AudioChannel
    samples: np.ndarray
    sample_rate: int
    start_ms: int
    end_ms: int
    speech_gated: bool = False
    voiced_samples: Optional[np.ndarray] = None

    @property
    def duration_ms(self) -> int:
        return max(0, self.end_ms - self.start_ms)


@dataclass(slots=True)
class SpeakerProfile:
    """Registered or session-discovered speaker identity and role metadata."""

    speaker_id: str
    display_name: str
    role: str = ""
    is_local_user: bool = False
    is_registered: bool = False
    embedding: Optional[np.ndarray] = None
    sample_count: int = 1
    exemplars: list[np.ndarray] = field(default_factory=list)
    anchor_duration_ms: int = 0


@dataclass(slots=True)
class TranscriptTurn:
    """Single attributed utterance in a meeting transcript."""

    turn_id: str
    meeting_id: str
    channel: AudioChannel
    speaker_id: str
    speaker_name: str
    speaker_role: str
    text: str
    start_ms: int
    end_ms: int
    confidence: float = 1.0
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    audio_rel_path: str = ""

    def format_for_llm(self) -> str:
        """Render turn as structured dialogue line for LLM summarization."""
        role_suffix = f"({self.speaker_role})" if self.speaker_role else ""
        sec = max(0, self.start_ms // 1000)
        mm, ss = divmod(sec, 60)
        hh, mm = divmod(mm, 60)
        ts = f"{hh:02d}:{mm:02d}:{ss:02d}"
        return f"[{ts}][{self.speaker_name}{role_suffix}]: {self.text}"


@dataclass(slots=True)
class MeetingSummary:
    """Structured meeting summary produced by an LLM provider."""

    meeting_id: str
    is_incremental: bool
    content_markdown: str
    model_used: str
    provider_used: str
    turn_count_covered: int
    created_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass(slots=True)
class MeetingSession:
    """Metadata for an active or historical meeting session."""

    meeting_id: str
    title: str
    status: MeetingStatus
    started_at: str
    ended_at: Optional[str] = None
    external_meeting_code: Optional[str] = None
