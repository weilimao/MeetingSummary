"""Neural speech gate (Silero VAD) and post-ASR text filtering to drop chimes and noise."""

from __future__ import annotations

import logging
from pathlib import Path
import threading
from typing import Any, Optional
import unicodedata
import numpy as np

logger = logging.getLogger(__name__)

NON_SPEECH_EVENTS: frozenset[str] = frozenset(
    {
        "<|BGM|>",
        "<|Applause|>",
        "<|Laughter|>",
        "<|Cry|>",
        "<|Sneeze|>",
        "<|Cough|>",
        "<|NOSPEECH|>",
    }
)


def is_meaningful_transcript(text: str) -> bool:
    """Return True only when text contains at least one non-punctuation letter or digit."""
    for ch in text:
        cat = unicodedata.category(ch)
        if cat[0] in ("L", "N"):
            return True
    return False


def is_non_speech_event(event_tag: str, text: str = "") -> bool:
    """Return True when SenseVoice marks non-speech audio without meaningful dialogue text."""
    cleaned = (event_tag or "").strip()
    if not cleaned or cleaned not in NON_SPEECH_EVENTS:
        return False
    if cleaned == "<|BGM|>":
        alnum_count = sum(1 for ch in text if unicodedata.category(ch)[0] in ("L", "N"))
        return alnum_count < 6
    return True


class SileroSpeechGate:
    """Filters out system notification sounds, clicks, and ambient noise via Silero VAD."""

    def __init__(
        self,
        model_path: str | Path,
        threshold: float = 0.35,
        enabled: bool = True,
    ) -> None:
        self._model_path = Path(model_path)
        self._threshold = float(threshold)
        self._enabled = bool(enabled)
        self._lock = threading.Lock()
        self._vad: Any = None
        self._split_vad: Any = None
        self._warned_missing = False

    def _ensure_loaded(self) -> Optional[Any]:
        if not self._enabled:
            return None
        if self._vad is not None:
            return self._vad

        with self._lock:
            if self._vad is not None:
                return self._vad
            if not self._model_path.is_file():
                if not self._warned_missing:
                    logger.warning(
                        "Silero VAD model not found at %s; skipping neural chime filter.",
                        self._model_path,
                    )
                    self._warned_missing = True
                return None

            import sherpa_onnx

            cfg = sherpa_onnx.VadModelConfig(
                silero_vad=sherpa_onnx.SileroVadModelConfig(
                    model=str(self._model_path),
                    threshold=self._threshold,
                    min_silence_duration=0.25,
                    min_speech_duration=0.10,
                    window_size=512,
                    max_speech_duration=20.0,
                ),
                sample_rate=16000,
                num_threads=1,
                provider="cpu",
                debug=False,
            )
            self._vad = sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=30)
            logger.info(
                "Loaded Silero VAD speech gate model=%s threshold=%.2f",
                self._model_path,
                self._threshold,
            )
            return self._vad

    def _ensure_split_loaded(self) -> Optional[Any]:
        if not self._enabled:
            return None
        if self._split_vad is not None:
            return self._split_vad
        if self._ensure_loaded() is None:
            return None

        with self._lock:
            if self._split_vad is not None:
                return self._split_vad
            import sherpa_onnx

            cfg = sherpa_onnx.VadModelConfig(
                silero_vad=sherpa_onnx.SileroVadModelConfig(
                    model=str(self._model_path),
                    threshold=self._threshold,
                    min_silence_duration=0.35,
                    min_speech_duration=0.12,
                    window_size=512,
                    max_speech_duration=20.0,
                ),
                sample_rate=16000,
                num_threads=1,
                provider="cpu",
                debug=False,
            )
            self._split_vad = sherpa_onnx.VoiceActivityDetector(cfg, buffer_size_in_seconds=30)
            return self._split_vad

    def split_speech_regions(
        self,
        samples: np.ndarray,
        sample_rate: int,
    ) -> list[tuple[int, int]]:
        """Return non-overlapping (start_sample, end_sample) speech intervals separated by micro-pauses."""
        return [
            padded
            for padded, _core in self.split_speech_regions_with_bounds(samples, sample_rate)
        ]

    def split_speech_regions_with_bounds(
        self,
        samples: np.ndarray,
        sample_rate: int,
    ) -> list[tuple[tuple[int, int], tuple[int, int]]]:
        """Return pairs of (padded_interval, unpadded_core_interval) for ASR and pure-speech voiceprints."""
        if samples.size == 0:
            return []
        if not self._enabled or sample_rate != 16000:
            full = (0, int(samples.size))
            return [(full, full)]

        vad = self._ensure_split_loaded()
        if vad is None:
            full = (0, int(samples.size))
            return [(full, full)]

        audio = np.asarray(samples, dtype=np.float32).reshape(-1)
        win = 512
        raw_intervals: list[tuple[int, int]] = []

        with self._lock:
            vad.reset()
            for idx in range(0, audio.size, win):
                chunk = audio[idx : idx + win]
                if chunk.size < win:
                    chunk = np.pad(chunk, (0, win - chunk.size))
                vad.accept_waveform(chunk)
            vad.flush()
            while not vad.empty():
                seg = vad.front
                seg_start = max(0, int(getattr(seg, "start", 0)))
                seg_len = len(getattr(seg, "samples", ()))
                if seg_len > 0:
                    raw_intervals.append((seg_start, min(audio.size, seg_start + seg_len)))
                vad.pop()

        if not raw_intervals:
            return []

        # Merge pauses <= 320ms that happen inside one speaker's utterance,
        # then expand each region cleanly up to the midpoint between neighbors.
        merge_gap = int(0.32 * sample_rate)
        merged: list[list[int]] = [[raw_intervals[0][0], raw_intervals[0][1]]]
        for st, ed in raw_intervals[1:]:
            if st - merged[-1][1] <= merge_gap:
                merged[-1][1] = max(merged[-1][1], ed)
            else:
                merged.append([st, ed])

        pad = int(0.16 * sample_rate)
        result: list[tuple[tuple[int, int], tuple[int, int]]] = []
        for idx, (st, ed) in enumerate(merged):
            left_bound = 0 if idx == 0 else (merged[idx - 1][1] + st) // 2
            right_bound = audio.size if idx == len(merged) - 1 else (ed + merged[idx + 1][0]) // 2
            padded_interval = (max(left_bound, st - pad), min(right_bound, ed + pad))
            core_interval = (st, ed)
            result.append((padded_interval, core_interval))
        return result

    def filter_speech(self, samples: np.ndarray, sample_rate: int) -> Optional[np.ndarray]:
        """Confirm human speech via Silero VAD and keep a 350ms onset/tail safety margin."""
        if not self._enabled:
            return samples
        if samples.size == 0 or sample_rate != 16000:
            return samples if samples.size > 0 else None

        vad = self._ensure_loaded()
        if vad is None:
            return samples

        audio = np.asarray(samples, dtype=np.float32).reshape(-1)
        win = 512
        first_start: Optional[int] = None
        last_end = 0

        with self._lock:
            vad.reset()
            for idx in range(0, audio.size, win):
                chunk = audio[idx : idx + win]
                if chunk.size < win:
                    chunk = np.pad(chunk, (0, win - chunk.size))
                vad.accept_waveform(chunk)
            vad.flush()
            while not vad.empty():
                seg = vad.front
                seg_start = int(getattr(seg, "start", 0))
                seg_len = len(getattr(seg, "samples", ()))
                if seg_len > 0:
                    if first_start is None:
                        first_start = seg_start
                    last_end = max(last_end, seg_start + seg_len)
                vad.pop()

        if first_start is None or last_end <= first_start:
            return None

        pad = int(0.35 * sample_rate)
        clipped_start = max(0, first_start - pad)
        clipped_end = min(audio.size, last_end + pad)
        return audio[clipped_start:clipped_end]

    def extract_pure_speech(self, samples: np.ndarray, sample_rate: int) -> Optional[np.ndarray]:
        """Strip all leading/trailing silence and pauses, returning pure voiced frames for voiceprints."""
        if not self._enabled or samples.size == 0 or sample_rate != 16000:
            return samples if samples.size > 0 else None

        vad = self._ensure_loaded()
        if vad is None:
            return samples

        audio = np.asarray(samples, dtype=np.float32).reshape(-1)
        win = 512
        parts: list[np.ndarray] = []

        with self._lock:
            vad.reset()
            for idx in range(0, audio.size, win):
                chunk = audio[idx : idx + win]
                if chunk.size < win:
                    chunk = np.pad(chunk, (0, win - chunk.size))
                vad.accept_waveform(chunk)
            vad.flush()
            while not vad.empty():
                seg = np.asarray(getattr(vad.front, "samples", ()), dtype=np.float32)
                if seg.size > 0:
                    parts.append(seg)
                vad.pop()

        if not parts:
            return None
        return parts[0] if len(parts) == 1 else np.concatenate(parts)
