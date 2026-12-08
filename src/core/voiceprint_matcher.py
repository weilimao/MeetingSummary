"""Emotion-robust multi-exemplar voiceprint scoring and gray-zone pending cluster tracker."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional
import numpy as np

from src.shared.models import SpeakerProfile


def cosine_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
    """Compute cosine similarity between two 1D speaker embedding vectors."""
    a = np.asarray(vec_a, dtype=np.float32).reshape(-1)
    b = np.asarray(vec_b, dtype=np.float32).reshape(-1)
    if a.size == 0 or b.size == 0 or a.size != b.size:
        return 0.0
    norm_a = float(np.linalg.norm(a))
    norm_b = float(np.linalg.norm(b))
    if norm_a <= 1e-12 or norm_b <= 1e-12:
        return 0.0
    return float(np.dot(a, b) / (norm_a * norm_b))


def normalize_embedding(vec: np.ndarray) -> np.ndarray:
    """Return L2-normalized float32 1D embedding vector."""
    arr = np.asarray(vec, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(arr))
    if norm <= 1e-12:
        return arr
    return (arr / norm).astype(np.float32)


def score_profile(emb: np.ndarray, profile: SpeakerProfile) -> float:
    """Score an embedding anchored on centroid with bounded multi-emotion exemplar boost."""
    if profile.embedding is None:
        return -1.0
    centroid_score = cosine_similarity(emb, profile.embedding)
    if not profile.exemplars:
        return centroid_score
    max_exemplar = max(cosine_similarity(emb, ex) for ex in profile.exemplars)
    blended = 0.60 * centroid_score + 0.40 * max_exemplar
    return min(blended, centroid_score + 0.12)


def best_match_with_margin(
    emb: np.ndarray,
    candidates: list[SpeakerProfile],
) -> tuple[Optional[SpeakerProfile], float, float]:
    """Return (best_profile, best_score, margin_over_second) across speaker candidates."""
    best_profile: Optional[SpeakerProfile] = None
    best_score = -1.0
    second_score = -1.0
    for cand in candidates:
        if cand.embedding is None:
            continue
        score = score_profile(emb, cand)
        if score > best_score:
            second_score = best_score
            best_score = score
            best_profile = cand
        elif score > second_score:
            second_score = score
    margin = best_score - second_score if second_score > -0.99 else 1.0
    return best_profile, best_score, margin


def update_centroid(profile: SpeakerProfile, new_emb: np.ndarray) -> None:
    """Smoothly update running L2-normalized centroid without overwriting initial anchor weight."""
    if profile.embedding is None:
        profile.embedding = new_emb
        profile.sample_count = 1
        return
    weight = min(profile.sample_count, 10)
    blended = (profile.embedding * weight + new_emb) / float(weight + 1)
    profile.embedding = normalize_embedding(blended)
    profile.sample_count = profile.sample_count + 1


def admit_exemplar_and_update_centroid(
    profile: SpeakerProfile,
    new_emb: np.ndarray,
    score: float,
    margin: float,
    duration_ms: int,
    cluster_threshold: float,
    new_speaker_min_ms: int,
    update_centroid_allowed: bool = True,
    max_exemplars: int = 5,
) -> None:
    """Absorb high-purity tonal variants into exemplars while preventing cluster contamination."""
    centroid_score = cosine_similarity(new_emb, profile.embedding) if profile.embedding is not None else score
    if update_centroid_allowed:
        if profile.anchor_duration_ms < new_speaker_min_ms and 1200 <= duration_ms <= 5500:
            profile.anchor_duration_ms = duration_ms
            update_centroid(profile, new_emb)
        else:
            confident_anchor = max(cluster_threshold + 0.10, 0.70)
            if centroid_score >= confident_anchor and 1200 <= duration_ms <= 5500:
                update_centroid(profile, new_emb)

    # Reject >5s mixed-dialogue segments and low-centroid-confidence clips to prevent sponge drift.
    exemplar_floor = max(cluster_threshold + 0.02, 0.56)
    if (
        1000 <= duration_ms <= 5000
        and score >= cluster_threshold
        and centroid_score >= exemplar_floor
        and margin >= 0.12
    ):
        if not profile.exemplars and profile.embedding is not None:
            profile.exemplars.append(profile.embedding.copy())
        max_ex_sim = (
            max(cosine_similarity(new_emb, ex) for ex in profile.exemplars)
            if profile.exemplars
            else centroid_score
        )
        if 0.52 <= max_ex_sim <= 0.86:
            profile.exemplars.append(new_emb.copy())
            if len(profile.exemplars) > max_exemplars:
                # Preserve index 0 original anchor, evict oldest emotional variant at index 1.
                profile.exemplars.pop(1)


@dataclass
class _PendingCandidate:
    embedding: np.ndarray
    duration_ms: int
    last_seen_seq: int


class PendingClusterTracker:
    """Holds single-utterance gray-zone voiceprints until a second segment confirms a new speaker."""

    def __init__(
        self,
        confirm_similarity: float = 0.54,
        min_candidate_duration_ms: int = 900,
        max_candidates_per_channel: int = 10,
        ttl_turns: int = 40,
    ) -> None:
        self._confirm_similarity = confirm_similarity
        self._min_candidate_duration_ms = min_candidate_duration_ms
        self._max_candidates = max_candidates_per_channel
        self._ttl_turns = ttl_turns
        self._seq: dict[bool, int] = {False: 0, True: 0}
        self._pending: dict[bool, list[_PendingCandidate]] = {False: [], True: []}

    def clear(self) -> None:
        """Reset pending state between meetings."""
        self._seq = {False: 0, True: 0}
        self._pending = {False: [], True: []}

    def observe_ambiguous(
        self,
        is_local: bool,
        emb: np.ndarray,
        duration_ms: int,
    ) -> Optional[tuple[np.ndarray, list[np.ndarray]]]:
        """Return (blended_centroid, initial_exemplars) once a 2nd matching clip confirms a new speaker."""
        seq = self._seq[is_local] + 1
        self._seq[is_local] = seq
        pool = [
            cand for cand in self._pending[is_local] if (seq - cand.last_seen_seq) <= self._ttl_turns
        ]
        self._pending[is_local] = pool

        if duration_ms < self._min_candidate_duration_ms:
            return None

        best_idx = -1
        best_sim = -1.0
        for idx, cand in enumerate(pool):
            sim = cosine_similarity(emb, cand.embedding)
            if sim > best_sim:
                best_sim = sim
                best_idx = idx

        if best_idx >= 0 and best_sim >= self._confirm_similarity:
            matched = pool.pop(best_idx)
            blended = normalize_embedding((matched.embedding + emb) * 0.5)
            return blended, [matched.embedding.copy(), emb.copy()]

        pool.append(_PendingCandidate(embedding=emb.copy(), duration_ms=duration_ms, last_seen_seq=seq))
        if len(pool) > self._max_candidates:
            pool.pop(0)
        return None
