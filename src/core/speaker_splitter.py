"""Sub-segment speaker-change splitter using Silero micro-pauses and sliding-window embeddings."""

from __future__ import annotations

from typing import Optional
import numpy as np

from src.core.speaker_manager import cosine_similarity, normalize_embedding
from src.core.speech_gate import SileroSpeechGate
from src.shared.interfaces import SpeakerEmbeddingEngine
from src.shared.models import SpeechSegment


class SpeakerChangeSplitter:
    """Splits fast multi-speaker speech segments into single-speaker sub-segments."""

    def __init__(
        self,
        embedding_engine: Optional[SpeakerEmbeddingEngine],
        speech_gate: Optional[SileroSpeechGate] = None,
        change_threshold: float = 0.45,
        enabled: bool = True,
    ) -> None:
        self._embedding_engine = embedding_engine
        self._speech_gate = speech_gate
        self._change_threshold = float(change_threshold)
        self._enabled = bool(enabled)

    def set_embedding_engine(self, embedding_engine: Optional[SpeakerEmbeddingEngine]) -> None:
        self._embedding_engine = embedding_engine

    def set_speech_gate(self, speech_gate: Optional[SileroSpeechGate]) -> None:
        self._speech_gate = speech_gate

    def split(self, segment: SpeechSegment) -> list[SpeechSegment]:
        """Gate chimes, split micro-pauses, and detect rapid speaker transitions inside long segments."""
        if segment.samples.size == 0:
            return []

        if self._speech_gate is not None:
            split_with_bounds = getattr(self._speech_gate, "split_speech_regions_with_bounds", None)
            if callable(split_with_bounds):
                region_pairs = split_with_bounds(segment.samples, segment.sample_rate)
            else:
                region_pairs = [
                    (region, region)
                    for region in self._speech_gate.split_speech_regions(
                        segment.samples,
                        segment.sample_rate,
                    )
                ]
            if not region_pairs:
                return []
        else:
            full = (0, int(segment.samples.size))
            region_pairs = [(full, full)]

        sr = segment.sample_rate
        min_piece_samples = int(0.20 * sr)
        min_change_check_samples = int(4.0 * sr)
        output: list[SpeechSegment] = []
        already_gated = self._speech_gate is not None

        for (r_start, r_end), (core_start, core_end) in region_pairs:
            sub_samples = segment.samples[r_start:r_end]
            if sub_samples.size < min_piece_samples:
                continue

            if (
                self._enabled
                and self._embedding_engine is not None
                and sub_samples.size >= min_change_check_samples
                and sr == 16000
            ):
                local_cuts = self._detect_speaker_change_cuts(sub_samples, sr)
            else:
                local_cuts = [0, int(sub_samples.size)]

            for idx in range(len(local_cuts) - 1):
                c_start = local_cuts[idx]
                c_end = local_cuts[idx + 1]
                piece = sub_samples[c_start:c_end]
                if piece.size < min_piece_samples:
                    continue
                abs_start = r_start + c_start
                abs_end = r_start + c_end
                voiced_slice: Optional[np.ndarray] = None
                if already_gated:
                    v_start = max(abs_start, core_start)
                    v_end = min(abs_end, core_end)
                    if v_end > v_start:
                        voiced_slice = segment.samples[v_start:v_end]
                start_ms = segment.start_ms + int(round(abs_start * 1000 / sr))
                end_ms = segment.start_ms + int(round(abs_end * 1000 / sr))
                output.append(
                    SpeechSegment(
                        segment_id=f"{segment.segment_id}_{len(output)}",
                        channel=segment.channel,
                        samples=piece,
                        sample_rate=sr,
                        start_ms=start_ms,
                        end_ms=max(start_ms + 1, end_ms),
                        speech_gated=already_gated,
                        voiced_samples=voiced_slice,
                    )
                )

        return output

    def _detect_speaker_change_cuts(self, samples: np.ndarray, sample_rate: int) -> list[int]:
        """Use non-overlapping 1.2s embedding blocks to locate rapid speaker switches cheaply."""
        win = int(1.2 * sample_rate)
        hop = int(1.2 * sample_rate)
        min_part = int(1.2 * sample_rate)
        total = int(samples.size)

        if total < win * 2:
            return [0, total]

        windows: list[tuple[int, Optional[np.ndarray]]] = []
        for start in range(0, total - win + 1, hop):
            seg_win = samples[start : start + win]
            rms = float(np.sqrt(float(np.dot(seg_win, seg_win)) / seg_win.size))
            if rms < 0.002:
                windows.append((start, None))
                continue
            emb = self._embedding_engine.extract_embedding(seg_win, sample_rate)
            norm_emb = normalize_embedding(emb) if emb is not None else None
            windows.append((start, norm_emb))

        if len(windows) < 2:
            return [0, total]

        dips: list[tuple[int, float]] = []
        for k in range(len(windows) - 1):
            start_left, emb_left = windows[k]
            _start_right, emb_right = windows[k + 1]
            if emb_left is None or emb_right is None:
                continue
            sim = cosine_similarity(emb_left, emb_right)
            if sim < self._change_threshold:
                boundary = start_left + win
                dips.append((boundary, sim))

        if not dips:
            return [0, total]

        # Pick local minima separated by at least min_part (1.0s) from each other and segment edges.
        selected_boundaries: list[int] = []
        dips_sorted = sorted(dips, key=lambda item: item[1])
        for boundary, _sim in dips_sorted:
            if boundary < min_part or total - boundary < min_part:
                continue
            if any(abs(boundary - prev) < min_part for prev in selected_boundaries):
                continue
            refined = self._refine_low_energy_cut(samples, sample_rate, boundary)
            if refined >= min_part and total - refined >= min_part:
                selected_boundaries.append(refined)

        if not selected_boundaries:
            return [0, total]
        selected_boundaries.sort()
        return [0, *selected_boundaries, total]

    @staticmethod
    def _refine_low_energy_cut(samples: np.ndarray, sample_rate: int, center: int) -> int:
        """Snap split boundary to the lowest-energy 30ms frame within +-200ms of center."""
        search_radius = int(0.20 * sample_rate)
        frame = int(0.03 * sample_rate)
        lo = max(0, center - search_radius)
        hi = min(int(samples.size) - frame, center + search_radius)
        if hi <= lo:
            return center

        best_pos = center
        best_energy = float("inf")
        step = max(1, frame // 2)
        for pos in range(lo, hi + 1, step):
            seg = samples[pos : pos + frame]
            energy = float(np.mean(np.square(seg, dtype=np.float32)))
            if energy < best_energy:
                best_energy = energy
                best_pos = pos + frame // 2
        return best_pos
