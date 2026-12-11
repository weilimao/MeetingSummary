"""Speaker diarization, voiceprint registry matching, and role attribution manager."""

from __future__ import annotations

import logging
import threading
from typing import Optional
import uuid
import numpy as np

from src.core.speech_gate import SileroSpeechGate
from src.core.voiceprint_matcher import (
    PendingClusterTracker,
    admit_exemplar_and_update_centroid,
    best_match_with_margin,
    cosine_similarity,
    normalize_embedding,
)
from src.shared.config import SpeakerConfig
from src.shared.interfaces import SpeakerEmbeddingEngine, StorageRepo
from src.shared.models import AudioChannel, SpeakerProfile, SpeechSegment

logger = logging.getLogger(__name__)


class SpeakerManager:
    """Assigns stable speaker identities and business roles to speech segments.

    Resolution order for remote audio:
    1. Match against persisted registered voiceprints in StorageRepo.
    2. Match against active in-meeting speaker clusters and update cluster centroid.
    3. Create a new anonymous session speaker (发言人 1, 发言人 2, ...).
    4. Segments too short for stable embeddings fall back to the most recent remote speaker.
    """

    def __init__(
        self,
        config: SpeakerConfig,
        embedding_engine: Optional[SpeakerEmbeddingEngine],
        repo: StorageRepo,
        speech_gate: Optional[SileroSpeechGate] = None,
    ) -> None:
        self._config = config
        self._embedding_engine = embedding_engine
        self._repo = repo
        self._speech_gate = speech_gate
        self._lock = threading.Lock()
        self._registered: list[SpeakerProfile] = []
        self._session_speakers: dict[str, SpeakerProfile] = {}
        self._pending_tracker = PendingClusterTracker()
        self._local_counter = 0
        self._remote_counter = 0
        self._last_local_speaker_id: Optional[str] = None
        self._last_remote_speaker_id: Optional[str] = None
        self.reload_registry()

    def set_embedding_engine(self, embedding_engine: Optional[SpeakerEmbeddingEngine]) -> None:
        """Hot-swap speaker embedding engine when runtime mode changes."""
        with self._lock:
            self._embedding_engine = embedding_engine

    def set_speech_gate(self, speech_gate: Optional[SileroSpeechGate]) -> None:
        """Hot-swap Silero speech gate used to strip silence before extracting voiceprints."""
        with self._lock:
            self._speech_gate = speech_gate

    def reload_registry(self) -> None:
        """Load persisted speaker voiceprints from storage."""
        with self._lock:
            self._registered = [
                vp for vp in self._repo.list_voiceprints() if vp.embedding is not None
            ]

    def reset_session(self) -> None:
        """Reset transient in-meeting clusters when starting a new meeting."""
        with self._lock:
            self._session_speakers.clear()
            self._pending_tracker.clear()
            self._local_counter = 0
            self._remote_counter = 0
            self._last_local_speaker_id = None
            self._last_remote_speaker_id = None

    def identify(self, segment: SpeechSegment) -> SpeakerProfile:
        """Identify speaker profile for a given speech segment."""
        is_local = segment.channel == AudioChannel.LOCAL_MIC
        if is_local and not self._config.local_multi_speaker:
            return SpeakerProfile(
                speaker_id="local_me",
                display_name=self._config.local_user_name,
                role=self._config.local_user_role,
                is_local_user=True,
                is_registered=True,
            )

        return self._identify_by_voiceprint(segment, is_local=is_local)

    def _identify_by_voiceprint(self, segment: SpeechSegment, is_local: bool) -> SpeakerProfile:
        if not self._config.enabled or self._embedding_engine is None:
            return self._fallback_speaker(is_local=is_local)

        if segment.voiced_samples is not None and segment.voiced_samples.size > 0:
            emb_samples = segment.voiced_samples
            voiced_ms = int(round(emb_samples.size * 1000 / max(1, segment.sample_rate)))
        else:
            emb_samples = segment.samples
            voiced_ms = segment.duration_ms
            if self._speech_gate is not None and not segment.speech_gated:
                pure = self._speech_gate.extract_pure_speech(segment.samples, segment.sample_rate)
                if pure is None or pure.size == 0:
                    return self._fallback_speaker(is_local=is_local)
                emb_samples = pure
                voiced_ms = int(round(pure.size * 1000 / segment.sample_rate))

        if voiced_ms < self._config.min_embedding_duration_ms:
            return self._fallback_speaker(is_local=is_local)

        max_emb_ms = getattr(self._config, "max_embedding_duration_ms", 3500)
        emb_input = self._select_core_speech(emb_samples, segment.sample_rate, max_emb_ms)
        emb = self._embedding_engine.extract_embedding(emb_input, segment.sample_rate)
        if emb is None:
            return self._fallback_speaker(is_local=is_local)

        norm_emb = normalize_embedding(emb)

        with self._lock:
            reg_match, reg_score, reg_margin = best_match_with_margin(norm_emb, self._registered)
            if reg_match is not None and reg_score >= self._config.registry_match_threshold:
                profile = self._ensure_session_profile_from_registered(reg_match, is_local=is_local)
                admit_exemplar_and_update_centroid(
                    profile,
                    norm_emb,
                    score=reg_score,
                    margin=reg_margin,
                    duration_ms=voiced_ms,
                    cluster_threshold=self._config.registry_match_threshold,
                    new_speaker_min_ms=self._config.new_speaker_min_duration_ms,
                    update_centroid_allowed=False,
                )
                self._set_last_speaker_id(is_local, profile.speaker_id)
                logger.info(
                    "[speaker] ch=%s voiced=%dms reg_match=%s score=%.3f ex=%d",
                    segment.channel.value,
                    voiced_ms,
                    profile.display_name,
                    reg_score,
                    len(profile.exemplars),
                )
                return profile

            session_candidates = [
                sp
                for sp in self._session_speakers.values()
                if sp.embedding is not None and sp.is_local_user == is_local
            ]
            sess_match, sess_score, sess_margin = best_match_with_margin(norm_emb, session_candidates)
            if sess_match is not None and sess_score >= self._config.cluster_match_threshold:
                admit_exemplar_and_update_centroid(
                    sess_match,
                    norm_emb,
                    score=sess_score,
                    margin=sess_margin,
                    duration_ms=voiced_ms,
                    cluster_threshold=self._config.cluster_match_threshold,
                    new_speaker_min_ms=self._config.new_speaker_min_duration_ms,
                    update_centroid_allowed=(not sess_match.is_registered),
                )
                self._set_last_speaker_id(is_local, sess_match.speaker_id)
                logger.info(
                    "[speaker] ch=%s voiced=%dms match=%s score=%.3f ex=%d -> kept",
                    segment.channel.value,
                    voiced_ms,
                    sess_match.display_name,
                    sess_score,
                    len(sess_match.exemplars),
                )
                return sess_match

            gray_floor = self._config.pending_confirm_threshold
            if session_candidates and voiced_ms < self._config.new_speaker_min_duration_ms:
                if sess_match is not None and sess_score >= gray_floor:
                    self._set_last_speaker_id(is_local, sess_match.speaker_id)
                    logger.info(
                        "[speaker] ch=%s voiced=%dms short_best=%s score=%.3f (<thresh)",
                        segment.channel.value,
                        voiced_ms,
                        sess_match.display_name,
                        sess_score,
                    )
                    return sess_match
                fb = self._fallback_speaker_locked(is_local=is_local)
                logger.info(
                    "[speaker] ch=%s voiced=%dms short_fallback=%s best_score=%.3f",
                    segment.channel.value,
                    voiced_ms,
                    fb.display_name,
                    sess_score,
                )
                return fb

            if session_candidates and sess_match is not None and sess_score >= gray_floor:
                confirmed = self._pending_tracker.observe_ambiguous(
                    is_local=is_local,
                    emb=norm_emb,
                    duration_ms=voiced_ms,
                )
                if confirmed is None:
                    self._set_last_speaker_id(is_local, sess_match.speaker_id)
                    logger.info(
                        "[speaker] ch=%s voiced=%dms gray_assign=%s score=%.3f (pending confirm)",
                        segment.channel.value,
                        voiced_ms,
                        sess_match.display_name,
                        sess_score,
                    )
                    return sess_match

                blended_emb, init_exemplars = confirmed
                created = self._create_anonymous_speaker(
                    is_local=is_local,
                    embedding=blended_emb,
                    duration_ms=voiced_ms,
                    exemplars=init_exemplars,
                )
                self._session_speakers[created.speaker_id] = created
                self._set_last_speaker_id(is_local, created.speaker_id)
                logger.info(
                    "[speaker] ch=%s voiced=%dms best_score=%.3f -> CONFIRMED NEW %s",
                    segment.channel.value,
                    voiced_ms,
                    sess_score,
                    created.display_name,
                )
                return created

            created = self._create_anonymous_speaker(
                is_local=is_local,
                embedding=norm_emb,
                duration_ms=voiced_ms,
            )
            self._session_speakers[created.speaker_id] = created
            self._set_last_speaker_id(is_local, created.speaker_id)
            logger.info(
                "[speaker] ch=%s voiced=%dms best_score=%.3f -> NEW %s",
                segment.channel.value,
                voiced_ms,
                sess_score,
                created.display_name,
            )
            return created

    def rename_speaker(
        self,
        meeting_id: str,
        speaker_id: str,
        new_name: str,
        new_role: str = "",
        persist_voiceprint: bool = False,
    ) -> Optional[SpeakerProfile]:
        """Rename a speaker, merge clusters if the target name already exists, and optionally persist."""
        cleaned_name = new_name.strip()
        if not cleaned_name:
            raise ValueError("Speaker display name must not be empty")
        cleaned_role = new_role.strip()

        with self._lock:
            profile = self._session_speakers.get(speaker_id)
            merge_target = next(
                (
                    sp
                    for sp in self._session_speakers.values()
                    if sp.speaker_id != speaker_id and sp.display_name == cleaned_name
                ),
                None,
            )

            if merge_target is not None:
                resolved_role = cleaned_role or merge_target.role
                merge_target.role = resolved_role
                if profile is not None and profile.embedding is not None:
                    self._merge_embeddings(merge_target, profile)
                self._session_speakers.pop(speaker_id, None)
                if self._last_local_speaker_id == speaker_id:
                    self._last_local_speaker_id = merge_target.speaker_id
                if self._last_remote_speaker_id == speaker_id:
                    self._last_remote_speaker_id = merge_target.speaker_id
                self._repo.merge_turns_speaker(
                    meeting_id,
                    from_speaker_id=speaker_id,
                    to_speaker_id=merge_target.speaker_id,
                    new_name=cleaned_name,
                    new_role=resolved_role,
                )
                active_profile = merge_target
            else:
                if profile is None:
                    profile = SpeakerProfile(
                        speaker_id=speaker_id,
                        display_name=cleaned_name,
                        role=cleaned_role,
                        is_local_user=(speaker_id == "local_me" or speaker_id.startswith("local_")),
                    )
                    self._session_speakers[speaker_id] = profile
                else:
                    profile.display_name = cleaned_name
                    profile.role = cleaned_role

                self._repo.update_turns_speaker(meeting_id, speaker_id, cleaned_name, cleaned_role)
                active_profile = profile

            if persist_voiceprint and active_profile.embedding is not None:
                active_profile.is_registered = True
                self._repo.upsert_voiceprint(active_profile)
                self._registered = [
                    vp for vp in self._repo.list_voiceprints() if vp.embedding is not None
                ]
            return active_profile

    def enroll_voiceprint(
        self,
        display_name: str,
        role: str,
        samples: np.ndarray,
        sample_rate: int = 16000,
    ) -> SpeakerProfile:
        """Enroll a clean 3-second solo voiceprint directly into the persistent registry."""
        cleaned_name = display_name.strip()
        if not cleaned_name:
            raise ValueError("请输入说话人姓名。")
        if self._embedding_engine is None:
            raise RuntimeError("声纹模型未启用或尚未就绪。")

        emb_samples = samples
        voiced_ms = int(round(samples.size * 1000 / max(1, sample_rate)))
        if self._speech_gate is not None:
            pure = self._speech_gate.extract_pure_speech(samples, sample_rate)
            if pure is None or pure.size == 0:
                raise ValueError("未检测到有效人声，请靠近麦克风清晰说话 2~3 秒。")
            emb_samples = pure
            voiced_ms = int(round(pure.size * 1000 / max(1, sample_rate)))

        if voiced_ms < 1000:
            raise ValueError(f"有效人声过短（{voiced_ms}ms），请连续说话至少 1.5 秒。")

        norm_emb = self._extract_enrollment_embedding(emb_samples, sample_rate, voiced_ms)
        if norm_emb is None:
            raise RuntimeError("声纹特征提取失败，请检查离线声纹模型是否已下载。")
        existing_vp = next(
            (vp for vp in self._registered if vp.display_name == cleaned_name and vp.embedding is not None),
            None,
        )
        if existing_vp is not None and existing_vp.embedding is not None:
            w = max(1, existing_vp.sample_count)
            merged_vec = normalize_embedding((existing_vp.embedding * w + norm_emb) / float(w + 1))
            profile = SpeakerProfile(
                speaker_id=existing_vp.speaker_id,
                display_name=cleaned_name,
                role=role.strip() or existing_vp.role or "团队成员",
                is_local_user=False,
                is_registered=True,
                embedding=merged_vec,
                sample_count=w + 1,
                anchor_duration_ms=voiced_ms,
            )
        else:
            profile = SpeakerProfile(
                speaker_id=f"vp_{uuid.uuid4().hex[:8]}",
                display_name=cleaned_name,
                role=role.strip() or "团队成员",
                is_local_user=False,
                is_registered=True,
                embedding=norm_emb,
                sample_count=1,
                anchor_duration_ms=voiced_ms,
            )
        self._repo.upsert_voiceprint(profile)
        self.reload_registry()
        return profile

    def _extract_enrollment_embedding(
        self,
        samples: np.ndarray,
        sample_rate: int,
        voiced_ms: int,
    ) -> Optional[np.ndarray]:
        """Extract normalized voiceprint vector; blend up to 3 core windows for long imported audio."""
        assert self._embedding_engine is not None
        if voiced_ms <= 5000 or sample_rate <= 0:
            emb = self._embedding_engine.extract_embedding(samples, sample_rate)
            return normalize_embedding(emb) if emb is not None else None

        win_samples = int(3.5 * sample_rate)
        if samples.size <= win_samples:
            emb = self._embedding_engine.extract_embedding(samples, sample_rate)
            return normalize_embedding(emb) if emb is not None else None

        max_chunks = 3
        span = samples.size - win_samples
        starts = sorted({int(round(span * i / (max_chunks - 1))) for i in range(max_chunks)})
        vectors: list[np.ndarray] = []
        for st in starts:
            chunk = samples[st : st + win_samples]
            emb = self._embedding_engine.extract_embedding(chunk, sample_rate)
            if emb is not None:
                vectors.append(normalize_embedding(emb))
        if not vectors:
            return None
        return normalize_embedding(np.mean(vectors, axis=0))

    @staticmethod
    def _select_core_speech(
        samples: np.ndarray,
        sample_rate: int,
        max_duration_ms: int,
    ) -> np.ndarray:
        """Pick the highest-energy contiguous slice up to max_duration_ms to avoid redundant ONNX work."""
        max_samples = int(max(500, max_duration_ms) * sample_rate / 1000)
        if samples.size <= max_samples or sample_rate <= 0:
            return samples
        step = max(1, int(0.5 * sample_rate))
        best_start = 0
        best_energy = -1.0
        for start in range(0, samples.size - max_samples + 1, step):
            window = samples[start : start + max_samples]
            energy = float(np.dot(window, window))
            if energy > best_energy:
                best_energy = energy
                best_start = start
        return samples[best_start : best_start + max_samples]

    @staticmethod
    def _merge_embeddings(target: SpeakerProfile, source: SpeakerProfile) -> None:
        if source.embedding is None:
            return
        if target.embedding is None:
            target.embedding = source.embedding
            target.sample_count = max(1, source.sample_count)
        else:
            w1 = max(1, target.sample_count)
            w2 = max(1, source.sample_count)
            blended = (target.embedding * w1 + source.embedding * w2) / float(w1 + w2)
            target.embedding = normalize_embedding(blended)
            target.sample_count = w1 + w2
        for ex in source.exemplars:
            if len(target.exemplars) >= 10:
                break
            target.exemplars.append(ex.copy())

    def list_session_speakers(self) -> list[SpeakerProfile]:
        """Return all speakers detected in the current meeting session."""
        with self._lock:
            if self._config.local_multi_speaker:
                return list(self._session_speakers.values())
            local = SpeakerProfile(
                speaker_id="local_me",
                display_name=self._config.local_user_name,
                role=self._config.local_user_role,
                is_local_user=True,
                is_registered=True,
            )
            return [local, *self._session_speakers.values()]

    def _set_last_speaker_id(self, is_local: bool, speaker_id: str) -> None:
        if is_local:
            self._last_local_speaker_id = speaker_id
        else:
            self._last_remote_speaker_id = speaker_id

    def _create_anonymous_speaker(
        self,
        is_local: bool,
        embedding: Optional[np.ndarray] = None,
        duration_ms: int = 0,
        exemplars: Optional[list[np.ndarray]] = None,
    ) -> SpeakerProfile:
        init_exemplars = exemplars if exemplars is not None else ([embedding.copy()] if embedding is not None else [])
        if is_local:
            self._local_counter += 1
            return SpeakerProfile(
                speaker_id=f"local_{uuid.uuid4().hex[:8]}",
                display_name=f"本地发言人 {self._local_counter}",
                role=self._config.local_user_role,
                is_local_user=True,
                is_registered=False,
                embedding=embedding,
                sample_count=1 if embedding is not None else 0,
                exemplars=init_exemplars,
                anchor_duration_ms=duration_ms,
            )
        self._remote_counter += 1
        return SpeakerProfile(
            speaker_id=f"spk_{uuid.uuid4().hex[:8]}",
            display_name=f"发言人 {self._remote_counter}",
            role="远端参会人",
            is_local_user=False,
            is_registered=False,
            embedding=embedding,
            sample_count=1 if embedding is not None else 0,
            exemplars=init_exemplars,
            anchor_duration_ms=duration_ms,
        )

    def _fallback_speaker(self, is_local: bool) -> SpeakerProfile:
        with self._lock:
            return self._fallback_speaker_locked(is_local=is_local)

    def _fallback_speaker_locked(self, is_local: bool) -> SpeakerProfile:
        last_id = self._last_local_speaker_id if is_local else self._last_remote_speaker_id
        if last_id and last_id in self._session_speakers:
            return self._session_speakers[last_id]

        same_channel = [
            sp for sp in self._session_speakers.values() if sp.is_local_user == is_local
        ]
        if not same_channel:
            created = self._create_anonymous_speaker(is_local=is_local, embedding=None)
            self._session_speakers[created.speaker_id] = created
            self._set_last_speaker_id(is_local, created.speaker_id)
            return created
        first = same_channel[0]
        self._set_last_speaker_id(is_local, first.speaker_id)
        return first

    def _ensure_session_profile_from_registered(
        self,
        reg: SpeakerProfile,
        is_local: bool,
    ) -> SpeakerProfile:
        existing = self._session_speakers.get(reg.speaker_id)
        if existing is not None:
            return existing
        cloned = SpeakerProfile(
            speaker_id=reg.speaker_id,
            display_name=reg.display_name,
            role=reg.role,
            is_local_user=is_local,
            is_registered=True,
            embedding=reg.embedding.copy() if reg.embedding is not None else None,
            sample_count=reg.sample_count,
            exemplars=[reg.embedding.copy()] if reg.embedding is not None else [],
            anchor_duration_ms=2000,
        )
        self._session_speakers[cloned.speaker_id] = cloned
        return cloned
