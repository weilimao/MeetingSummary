"""Unit tests for speaker diarization, voiceprint registry matching, and renaming."""

from __future__ import annotations

from pathlib import Path
import numpy as np

from src.adapters.sqlite_repo import SqliteStorageRepo
from src.core.speaker_manager import SpeakerManager
from src.shared.config import SpeakerConfig
from src.shared.models import (
    AudioChannel,
    MeetingSession,
    MeetingStatus,
    SpeakerProfile,
    SpeechSegment,
    TranscriptTurn,
)


class _StubEmbeddingEngine:
    """Deterministic embedding engine returning vectors encoded in segment samples[0:3]."""

    def extract_embedding(self, samples: np.ndarray, sample_rate: int):
        vec = np.zeros(8, dtype=np.float32)
        vec[:3] = samples[:3]
        return vec


def _make_segment(
    channel: AudioChannel,
    sig_vec: tuple[float, float, float],
    start_ms: int = 0,
    duration_ms: int = 2000,
) -> SpeechSegment:
    arr = np.zeros(int(16000 * duration_ms / 1000), dtype=np.float32)
    arr[0], arr[1], arr[2] = sig_vec
    return SpeechSegment(
        segment_id=f"seg_{start_ms}",
        channel=channel,
        samples=arr,
        sample_rate=16000,
        start_ms=start_ms,
        end_ms=start_ms + duration_ms,
    )


def test_voiceprint_match_and_clustering(tmp_path: Path) -> None:
    """Verify local mic attribution, registered voiceprint hit, online clustering, and rename."""
    repo = SqliteStorageRepo(tmp_path / "spk_test.db")
    repo.initialize()
    try:
        reg_vec = np.zeros(8, dtype=np.float32)
        reg_vec[0] = 1.0
        repo.upsert_voiceprint(
            SpeakerProfile(
                speaker_id="vp_zhang",
                display_name="张工",
                role="后端架构师",
                is_registered=True,
                embedding=reg_vec,
                sample_count=3,
            )
        )

        cfg = SpeakerConfig(
            enabled=True,
            registry_match_threshold=0.80,
            cluster_match_threshold=0.80,
            min_embedding_duration_ms=1000,
            local_multi_speaker=False,
            local_user_name="我",
            local_user_role="主持人",
        )
        mgr = SpeakerManager(cfg, _StubEmbeddingEngine(), repo)

        # 1. Local mic -> local user
        me = mgr.identify(_make_segment(AudioChannel.LOCAL_MIC, (0.0, 1.0, 0.0), start_ms=0))
        assert me.speaker_id == "local_me"
        assert me.display_name == "我"

        # 2. Remote matching registered voiceprint -> 张工
        zhang = mgr.identify(_make_segment(AudioChannel.REMOTE_LOOPBACK, (0.98, 0.05, 0.0), start_ms=2000))
        assert zhang.speaker_id == "vp_zhang"
        assert zhang.display_name == "张工"
        assert zhang.role == "后端架构师"

        # 3. Unknown speaker A -> 发言人 1, repeated voice stays same cluster
        unk1 = mgr.identify(_make_segment(AudioChannel.REMOTE_LOOPBACK, (0.0, 1.0, 0.0), start_ms=4000))
        unk1_again = mgr.identify(_make_segment(AudioChannel.REMOTE_LOOPBACK, (0.0, 0.99, 0.05), start_ms=6000))
        assert unk1.speaker_id == unk1_again.speaker_id
        assert unk1.display_name == "发言人 1"

        # 4. Different unknown speaker B -> 发言人 2
        unk2 = mgr.identify(_make_segment(AudioChannel.REMOTE_LOOPBACK, (0.0, 0.0, 1.0), start_ms=8000))
        assert unk2.speaker_id != unk1.speaker_id
        assert unk2.display_name == "发言人 2"

        # 5. Rename 发言人 1 -> 李经理 (产品) and persist voiceprint
        repo.create_meeting(
            MeetingSession(
                meeting_id="mtg_1",
                title="需求评审",
                status=MeetingStatus.RUNNING,
                started_at="2026-12-07T12:00:00Z",
            )
        )
        repo.save_turn(
            TranscriptTurn(
                turn_id="t1",
                meeting_id="mtg_1",
                channel=AudioChannel.REMOTE_LOOPBACK,
                speaker_id=unk1.speaker_id,
                speaker_name=unk1.display_name,
                speaker_role=unk1.role,
                text="这个需求下周上线",
                start_ms=4000,
                end_ms=6000,
            )
        )
        renamed = mgr.rename_speaker(
            meeting_id="mtg_1",
            speaker_id=unk1.speaker_id,
            new_name="李经理",
            new_role="产品经理",
            persist_voiceprint=True,
        )
        assert renamed is not None
        assert renamed.display_name == "李经理"

        turns = repo.list_turns("mtg_1")
        assert turns[0].speaker_name == "李经理"
        assert turns[0].speaker_role == "产品经理"
        assert any(vp.display_name == "李经理" for vp in repo.list_voiceprints())
    finally:
        repo.close()


def test_local_multi_speaker_clustering_and_persistence(tmp_path: Path) -> None:
    """Verify multiple people sharing local mic are separated, isolated from remote, and persisted."""
    repo = SqliteStorageRepo(tmp_path / "local_multi.db")
    repo.initialize()
    try:
        cfg = SpeakerConfig(
            enabled=True,
            registry_match_threshold=0.80,
            cluster_match_threshold=0.80,
            min_embedding_duration_ms=800,
            local_multi_speaker=True,
            local_user_role="本地参会人",
        )
        mgr = SpeakerManager(cfg, _StubEmbeddingEngine(), repo)

        local_a = mgr.identify(_make_segment(AudioChannel.LOCAL_MIC, (0.0, 1.0, 0.0), start_ms=0))
        local_b = mgr.identify(_make_segment(AudioChannel.LOCAL_MIC, (0.0, 0.0, 1.0), start_ms=2000))
        remote_c = mgr.identify(_make_segment(AudioChannel.REMOTE_LOOPBACK, (1.0, 0.0, 0.0), start_ms=4000))

        assert local_a.speaker_id != local_b.speaker_id
        assert local_a.display_name == "本地发言人 1"
        assert local_b.display_name == "本地发言人 2"
        assert remote_c.display_name == "发言人 1"

        # Short utterance on LOCAL_MIC must fall back to last local speaker (local_b), not remote_c
        short_local = mgr.identify(
            _make_segment(AudioChannel.LOCAL_MIC, (0.0, 0.0, 1.0), start_ms=6000, duration_ms=400)
        )
        assert short_local.speaker_id == local_b.speaker_id

        # Persist local_a voiceprint as "我 (项目经理)" and verify cross-session recall
        repo.create_meeting(
            MeetingSession(
                meeting_id="mtg_local",
                title="共享电脑会议",
                status=MeetingStatus.RUNNING,
                started_at="2026-12-07T14:50:00Z",
            )
        )
        mgr.rename_speaker(
            meeting_id="mtg_local",
            speaker_id=local_a.speaker_id,
            new_name="我",
            new_role="项目经理",
            persist_voiceprint=True,
        )

        mgr_next = SpeakerManager(cfg, _StubEmbeddingEngine(), repo)
        recalled = mgr_next.identify(_make_segment(AudioChannel.LOCAL_MIC, (0.0, 0.98, 0.05), start_ms=0))
        assert recalled.display_name == "我"
        assert recalled.role == "项目经理"
    finally:
        repo.close()


def test_three_local_speakers_and_anti_drift_guard(tmp_path: Path) -> None:
    """Verify 3 distinct local voices stay separate and borderline turns do not drift centroids."""
    repo = SqliteStorageRepo(tmp_path / "three_spk.db")
    repo.initialize()
    try:
        cfg = SpeakerConfig(
            enabled=True,
            registry_match_threshold=0.65,
            cluster_match_threshold=0.60,
            min_embedding_duration_ms=800,
            new_speaker_min_duration_ms=1400,
            local_multi_speaker=True,
        )
        mgr = SpeakerManager(cfg, _StubEmbeddingEngine(), repo)

        s1 = mgr.identify(_make_segment(AudioChannel.LOCAL_MIC, (1.0, 0.0, 0.0), start_ms=0))
        s2 = mgr.identify(_make_segment(AudioChannel.LOCAL_MIC, (0.0, 1.0, 0.0), start_ms=2000))

        # Short noisy < 1400ms clip (cos=0.48 < 0.60, >= 0.40) must NOT spawn a fake 3rd speaker
        short_clip = mgr.identify(
            _make_segment(AudioChannel.LOCAL_MIC, (0.48, 0.20, 0.85), start_ms=3000, duration_ms=1100)
        )
        assert short_clip.speaker_id == s1.speaker_id
        assert len([s for s in mgr.list_session_speakers() if s.is_local_user]) == 2

        # Moderate >= 1400ms clip (e.g. 1550ms) DOES create 本地发言人 3
        s3 = mgr.identify(
            _make_segment(AudioChannel.LOCAL_MIC, (0.0, 0.0, 1.0), start_ms=4500, duration_ms=1550)
        )
        assert len({s1.speaker_id, s2.speaker_id, s3.speaker_id}) == 3
        assert [s1.display_name, s2.display_name, s3.display_name] == [
            "本地发言人 1",
            "本地发言人 2",
            "本地发言人 3",
        ]

        # Borderline match with s1 (cos ~0.64 >= 0.60 but < 0.68): assigned to s1, centroid unchanged
        assert s1.embedding is not None
        centroid_before = s1.embedding.copy()
        borderline = mgr.identify(_make_segment(AudioChannel.LOCAL_MIC, (0.64, 0.54, 0.54), start_ms=6500))
        assert borderline.speaker_id == s1.speaker_id
        assert s1.sample_count == 1
        assert np.allclose(s1.embedding, centroid_before)

        # High-confidence match >= 0.70 updates s1 centroid cleanly without chaining
        confident = mgr.identify(_make_segment(AudioChannel.LOCAL_MIC, (0.95, 0.31, 0.0), start_ms=8500))
        assert confident.speaker_id == s1.speaker_id
        assert s1.sample_count == 2

        # When speech_gate strips silence so pure voiced_ms (900ms) < new_speaker_min_duration_ms (1200ms),
        # even a 2000ms padded segment must NOT create a 4th speaker
        class _TrimGate:
            def extract_pure_speech(self, samples: np.ndarray, sample_rate: int) -> np.ndarray:
                return samples[: int(0.9 * sample_rate)]

        mgr.set_speech_gate(_TrimGate())  # type: ignore[arg-type]
        padded_short = mgr.identify(
            _make_segment(AudioChannel.LOCAL_MIC, (0.58, 0.57, 0.57), start_ms=10500, duration_ms=2000)
        )
        assert padded_short.speaker_id == s1.speaker_id
        assert len([s for s in mgr.list_session_speakers() if s.is_local_user]) == 3

        # Ultra-short 450ms reply from s1 immediately after s3 must still match s1 (not fallback to s3)
        class _Short450Gate:
            def extract_pure_speech(self, samples: np.ndarray, sample_rate: int) -> np.ndarray:
                return samples[: int(0.45 * sample_rate)]

        cfg.min_embedding_duration_ms = 350
        mgr.set_speech_gate(_Short450Gate())  # type: ignore[arg-type]
        _ = mgr.identify(_make_segment(AudioChannel.LOCAL_MIC, (0.0, 0.0, 1.0), start_ms=12500))
        short_reply = mgr.identify(
            _make_segment(AudioChannel.LOCAL_MIC, (0.42, 0.10, 0.05), start_ms=14500, duration_ms=500)
        )
        assert short_reply.speaker_id == s1.speaker_id

        # 650ms clip even with low score must NOT spawn a fake speaker (prevents 644ms over-splitting)
        class _Medium650Gate:
            def extract_pure_speech(self, samples: np.ndarray, sample_rate: int) -> np.ndarray:
                return samples[: int(0.65 * sample_rate)]

        mgr2 = SpeakerManager(
            SpeakerConfig(
                enabled=True,
                cluster_match_threshold=0.52,
                min_embedding_duration_ms=350,
                new_speaker_min_duration_ms=1200,
                local_multi_speaker=True,
            ),
            _StubEmbeddingEngine(),
            repo,
            speech_gate=_Medium650Gate(),  # type: ignore[arg-type]
        )
        m1 = mgr2.identify(_make_segment(AudioChannel.LOCAL_MIC, (1.0, 0.0, 0.0), start_ms=0, duration_ms=1500))
        m2_short = mgr2.identify(_make_segment(AudioChannel.LOCAL_MIC, (0.20, 0.0, 0.98), start_ms=4000, duration_ms=800))
        assert m2_short.speaker_id == m1.speaker_id
        assert len([s for s in mgr2.list_session_speakers() if s.is_local_user]) == 1

        # Same-name rename merges clusters in DB and session memory, and enroll_voiceprint recalls cleanly
        repo.create_meeting(
            MeetingSession(
                meeting_id="mtg_merge",
                title="合并测试",
                status=MeetingStatus.RUNNING,
                started_at="2026-12-07T15:40:00Z",
            )
        )
        repo.save_turn(
            TranscriptTurn(
                turn_id="tm_1",
                meeting_id="mtg_merge",
                channel=AudioChannel.LOCAL_MIC,
                speaker_id=s1.speaker_id,
                speaker_name=s1.display_name,
                speaker_role=s1.role,
                text="第一句",
                start_ms=0,
                end_ms=2000,
            )
        )
        repo.save_turn(
            TranscriptTurn(
                turn_id="tm_2",
                meeting_id="mtg_merge",
                channel=AudioChannel.LOCAL_MIC,
                speaker_id=s3.speaker_id,
                speaker_name=s3.display_name,
                speaker_role=s3.role,
                text="误分出的第二句",
                start_ms=4500,
                end_ms=6050,
            )
        )
        mgr.rename_speaker("mtg_merge", s1.speaker_id, "张三", "开发")
        merged = mgr.rename_speaker("mtg_merge", s3.speaker_id, "张三", "")
        assert merged is not None
        assert merged.speaker_id == s1.speaker_id
        assert len([s for s in mgr.list_session_speakers() if s.is_local_user]) == 2
        db_turns = repo.list_turns("mtg_merge")
        assert all(t.speaker_id == s1.speaker_id and t.speaker_name == "张三" for t in db_turns)

        mgr.set_speech_gate(None)
        enrolled = mgr.enroll_voiceprint(
            "测试讲者",
            "主讲人",
            samples=_make_segment(AudioChannel.LOCAL_MIC, (0.0, 0.2, 0.98), duration_ms=2000).samples,
            sample_rate=16000,
        )
        assert enrolled.is_registered is True
        recalled_vp = mgr.identify(_make_segment(AudioChannel.LOCAL_MIC, (0.0, 0.2, 0.98), start_ms=16000))
        assert recalled_vp.display_name == "测试讲者"
    finally:
        repo.close()


def test_emotional_fluctuation_multi_exemplar_and_gray_zone_guard(tmp_path: Path) -> None:
    """Verify bounded multi-exemplar recall, anti-sponge guard, and gray-zone multi-speaker split."""
    repo = SqliteStorageRepo(tmp_path / "emotion_guard.db")
    repo.initialize()
    try:
        cfg = SpeakerConfig(
            enabled=True,
            registry_match_threshold=0.58,
            cluster_match_threshold=0.54,
            pending_confirm_threshold=0.42,
            min_embedding_duration_ms=350,
            new_speaker_min_duration_ms=1200,
            local_multi_speaker=True,
        )
        mgr = SpeakerManager(cfg, _StubEmbeddingEngine(), repo)

        # 1. Initial calm utterance establishes speaker 1
        s1 = mgr.identify(_make_segment(AudioChannel.LOCAL_MIC, (1.0, 0.0, 0.0), start_ms=0, duration_ms=1600))
        assert s1.display_name == "本地发言人 1"

        # 2. Mildly excited utterance (cos=0.76 >= 0.56) is absorbed into s1.exemplars
        mild = mgr.identify(_make_segment(AudioChannel.LOCAL_MIC, (0.76, 0.65, 0.0), start_ms=2000, duration_ms=1500))
        assert mild.speaker_id == s1.speaker_id
        assert len(s1.exemplars) == 2

        # 3. Strongly excited utterance (cos to calm centroid is 0.49 < 0.54, yet matches exemplar!)
        # score_profile = min(0.60*0.49 + 0.40*0.92, 0.49 + 0.12) = 0.61 >= 0.54 -> stays s1
        strong = mgr.identify(_make_segment(AudioChannel.LOCAL_MIC, (0.49, 0.87, 0.0), start_ms=4000, duration_ms=1500))
        assert strong.speaker_id == s1.speaker_id
        assert len([s for s in mgr.list_session_speakers() if s.is_local_user]) == 1

        # 4. >5500ms long mixed clip must NOT enter exemplars or shift centroid
        emb_before = s1.embedding.copy()
        ex_count_before = len(s1.exemplars)
        _ = mgr.identify(
            _make_segment(AudioChannel.LOCAL_MIC, (0.78, 0.0, 0.625), start_ms=6000, duration_ms=6500)
        )
        assert np.allclose(s1.embedding, emb_before)
        assert len(s1.exemplars) == ex_count_before

        # 5. Single gray-zone excursion (score ~0.48 in [0.42, 0.54)) stays pending, does NOT pollute s1
        gray_once = mgr.identify(
            _make_segment(AudioChannel.LOCAL_MIC, (0.48, 0.0, 0.877), start_ms=13000, duration_ms=1500)
        )
        assert gray_once.speaker_id == s1.speaker_id
        assert len([s for s in mgr.list_session_speakers() if s.is_local_user]) == 1
        assert len(s1.exemplars) == ex_count_before

        # 6. A genuinely recurring same-gender 2nd speaker in the gray zone splits cleanly on 2nd turn
        confirmed_s2 = mgr.identify(
            _make_segment(AudioChannel.LOCAL_MIC, (0.46, 0.0, 0.888), start_ms=15000, duration_ms=1500)
        )
        assert confirmed_s2.speaker_id != s1.speaker_id
        assert confirmed_s2.display_name == "本地发言人 2"
        assert len([s for s in mgr.list_session_speakers() if s.is_local_user]) == 2

        # 7. Repeated enrollment under the same name blends samples cleanly instead of duplicating
        vp1 = mgr.enroll_voiceprint(
            "测试讲者",
            "主讲人",
            samples=_make_segment(AudioChannel.LOCAL_MIC, (0.0, 0.0, 1.0), duration_ms=2000).samples,
            sample_rate=16000,
        )
        vp2 = mgr.enroll_voiceprint(
            "测试讲者",
            "主讲人",
            samples=_make_segment(AudioChannel.LOCAL_MIC, (0.0, 0.4, 0.916), duration_ms=2000).samples,
            sample_rate=16000,
        )
        assert vp1.speaker_id == vp2.speaker_id
        assert vp2.sample_count == 2
        assert len([v for v in repo.list_voiceprints() if v.display_name == "测试讲者"]) == 1
    finally:
        repo.close()


def test_core_speech_cap_and_skip_redundant_speech_gate(tmp_path: Path) -> None:
    """Verify speech_gated skips duplicate Silero pass and long segments cap embedding slice to max_ms."""
    seen_lengths: list[int] = []
    gate_calls = 0

    class _SpyEmbedder:
        def extract_embedding(self, samples: np.ndarray, sample_rate: int):
            seen_lengths.append(int(samples.size))
            return np.array([1.0, 0.0, 0.0], dtype=np.float32)

    class _SpyGate:
        def extract_pure_speech(self, samples: np.ndarray, sample_rate: int):
            nonlocal gate_calls
            gate_calls += 1
            return samples

    repo = SqliteStorageRepo(tmp_path / "cap_test.db")
    repo.initialize()
    try:
        cfg = SpeakerConfig(enabled=True, max_embedding_duration_ms=3500, local_multi_speaker=True)
        mgr = SpeakerManager(cfg, _SpyEmbedder(), repo, speech_gate=_SpyGate())  # type: ignore[arg-type]

        long_seg = SpeechSegment(
            segment_id="seg_long",
            channel=AudioChannel.REMOTE_LOOPBACK,
            samples=np.full(16000 * 8, 0.1, dtype=np.float32),
            sample_rate=16000,
            start_ms=0,
            end_ms=8000,
            speech_gated=True,
        )
        mgr.identify(long_seg)
        assert gate_calls == 0
        assert seen_lengths == [16000 * 3500 // 1000]
    finally:
        repo.close()
