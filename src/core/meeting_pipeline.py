"""End-to-end real-time meeting processing pipeline with worker queue and auto-summary."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import queue
import threading
import time
from typing import Callable, Optional
import uuid

from src.core.meeting_naming import resolve_start_meeting_title
from src.core.speaker_manager import SpeakerManager
from src.core.speaker_splitter import SpeakerChangeSplitter
from src.core.speech_gate import SileroSpeechGate, is_meaningful_transcript
from src.core.summarizer import MeetingSummarizer
from src.core.turn_audio_store import TurnAudioStore
from src.core.vad_segmenter import DualChannelVadSegmenter
from src.shared.config import AppConfig
from src.shared.event_bus import EventBus
from src.shared.interfaces import ASREngine, AudioSource, StorageRepo
from src.shared.models import (
    AudioChannel,
    AudioChunk,
    MeetingSession,
    MeetingStatus,
    MeetingSummary,
    SpeechSegment,
    TranscriptTurn,
)

logger = logging.getLogger(__name__)


class MeetingPipeline:
    """Orchestrates live audio capture, VAD segmentation, ASR, speaker attribution, and summarization."""

    def __init__(
        self,
        config: AppConfig,
        audio_source: AudioSource,
        vad: DualChannelVadSegmenter,
        asr_engine: ASREngine,
        speaker_manager: SpeakerManager,
        summarizer: MeetingSummarizer,
        repo: StorageRepo,
        event_bus: EventBus,
        speech_gate: Optional[SileroSpeechGate] = None,
        speaker_splitter: Optional[SpeakerChangeSplitter] = None,
        turn_audio_store: Optional[TurnAudioStore] = None,
    ) -> None:
        self._config = config
        self._audio_source = audio_source
        self._vad = vad
        self._asr_engine = asr_engine
        self._speaker_manager = speaker_manager
        self._summarizer = summarizer
        self._repo = repo
        self._event_bus = event_bus
        self._speech_gate = speech_gate
        self._speaker_splitter = speaker_splitter
        self._turn_audio_store = turn_audio_store

        self._lock = threading.Lock()
        self._active_session: Optional[MeetingSession] = None
        self._segment_queue: queue.Queue[Optional[SpeechSegment]] = queue.Queue()
        self._worker_thread: Optional[threading.Thread] = None
        self._summary_task: Optional[asyncio.Task] = None
        self._idle_flush_task: Optional[asyncio.Task] = None
        self._turns_since_last_summary = 0
        self._last_summary_text: Optional[str] = None
        self._last_summary_time = 0.0
        self._level_lock = threading.Lock()
        self._channel_rms: dict[str, float] = {
            AudioChannel.LOCAL_MIC.value: 0.0,
            AudioChannel.REMOTE_LOOPBACK.value: 0.0,
        }
        self._last_level_emit_ts = 0.0
        self._tap_lock = threading.Lock()
        self._chunk_taps: dict[str, Callable[[AudioChunk], None]] = {}
        if hasattr(self._audio_source, "set_on_devices_changed"):
            self._audio_source.set_on_devices_changed(self._on_audio_devices_changed)

    @property
    def active_session(self) -> Optional[MeetingSession]:
        return self._active_session

    def set_asr_engine(self, asr_engine: ASREngine) -> None:
        self._asr_engine = asr_engine

    def set_speech_gate(self, speech_gate: Optional[SileroSpeechGate]) -> None:
        self._speech_gate = speech_gate

    def set_speaker_splitter(self, speaker_splitter: Optional[SpeakerChangeSplitter]) -> None:
        self._speaker_splitter = speaker_splitter

    def is_capturing_channel(self, channel: AudioChannel) -> bool:
        """Return True when the pipeline is actively capturing the requested audio channel."""
        session = self._active_session
        if session is None or session.status != MeetingStatus.RUNNING:
            return False
        if channel == AudioChannel.LOCAL_MIC:
            return bool(self._config.audio.enable_mic)
        return bool(self._config.audio.enable_loopback)

    def add_chunk_tap(self, key: str, tap: Callable[[AudioChunk], None]) -> None:
        """Register a named passive audio chunk observer without overwriting other taps."""
        with self._tap_lock:
            self._chunk_taps[key] = tap

    def remove_chunk_tap(self, key: str) -> None:
        """Remove a named passive audio chunk observer if present."""
        with self._tap_lock:
            self._chunk_taps.pop(key, None)

    def set_chunk_tap(self, tap: Optional[Callable[[AudioChunk], None]]) -> None:
        """Register or clear the default passive chunk observer used by on-demand voice Q&A."""
        if tap is None:
            self.remove_chunk_tap("default")
        else:
            self.add_chunk_tap("default", tap)

    async def start_meeting(
        self,
        title: str = "",
        external_meeting_code: Optional[str] = None,
    ) -> MeetingSession:
        """Start capturing audio and running real-time transcription + attribution."""
        with self._lock:
            if self._active_session and self._active_session.status == MeetingStatus.RUNNING:
                raise RuntimeError("A meeting recording session is already running.")
            if not self._config.audio.enable_mic and not self._config.audio.enable_loopback:
                raise ValueError("请至少开启「本地麦克风」或「远端声音」中的一个监听通道。")

            meeting_id = f"mtg_{uuid.uuid4().hex[:10]}"
            session = MeetingSession(
                meeting_id=meeting_id,
                title=resolve_start_meeting_title(title),
                status=MeetingStatus.RUNNING,
                started_at=datetime.now(timezone.utc).isoformat(),
                external_meeting_code=external_meeting_code,
            )
            self._repo.create_meeting(session)
            self._speaker_manager.reset_session()
            self._vad.reset()
            with self._level_lock:
                self._channel_rms[AudioChannel.LOCAL_MIC.value] = 0.0
                self._channel_rms[AudioChannel.REMOTE_LOOPBACK.value] = 0.0
                self._last_level_emit_ts = 0.0
            self._active_session = session
            self._turns_since_last_summary = 0
            self._last_summary_text = None
            self._last_summary_time = time.monotonic()

            while not self._segment_queue.empty():
                try:
                    self._segment_queue.get_nowait()
                except queue.Empty:
                    break

            self._event_bus.bind_loop(asyncio.get_running_loop())
            self._worker_thread = threading.Thread(
                target=self._worker_loop,
                args=(meeting_id,),
                name="txhy-asr-worker",
                daemon=True,
            )
            self._worker_thread.start()

            try:
                self._audio_source.start(self._on_audio_chunk)
            except Exception:
                self._segment_queue.put(None)
                session.status = MeetingStatus.ENDED
                session.ended_at = datetime.now(timezone.utc).isoformat()
                self._repo.update_meeting_status(meeting_id, MeetingStatus.ENDED.value, session.ended_at)
                self._active_session = None
                raise

        self._summary_task = asyncio.create_task(self._auto_summary_loop(meeting_id))
        self._idle_flush_task = asyncio.create_task(self._idle_flush_loop(meeting_id))
        await self._event_bus.publish(
            "meeting.status",
            {"meeting_id": session.meeting_id, "status": session.status.value, "title": session.title},
        )
        initial_warning = getattr(self._audio_source, "last_warning", "")
        if initial_warning:
            await self._event_bus.publish(
                "pipeline.error",
                {"meeting_id": session.meeting_id, "message": initial_warning},
            )
        return session

    async def stop_meeting(self) -> Optional[MeetingSession]:
        """Stop capturing, drain buffered speech segments, and close the active session."""
        with self._lock:
            session = self._active_session
            if session is None:
                return None
            session.status = MeetingStatus.STOPPING

        if self._idle_flush_task is not None:
            self._idle_flush_task.cancel()
            try:
                await self._idle_flush_task
            except asyncio.CancelledError:
                pass
            self._idle_flush_task = None

        if self._summary_task is not None:
            self._summary_task.cancel()
            try:
                await self._summary_task
            except asyncio.CancelledError:
                pass
            self._summary_task = None

        self._audio_source.stop()
        for seg in self._vad.flush_all():
            self._segment_queue.put(seg)
        self._segment_queue.put(None)

        if self._worker_thread is not None:
            await asyncio.to_thread(self._worker_thread.join, 15.0)
            self._worker_thread = None

        await self._flush_final_incremental_summary(session.meeting_id)

        ended_at = datetime.now(timezone.utc).isoformat()
        session.status = MeetingStatus.ENDED
        session.ended_at = ended_at
        self._repo.update_meeting_status(session.meeting_id, MeetingStatus.ENDED.value, ended_at)
        self._active_session = None

        await self._event_bus.publish(
            "meeting.status",
            {"meeting_id": session.meeting_id, "status": session.status.value},
        )
        return session

    def process_segment_sync(self, meeting_id: str, segment: SpeechSegment) -> Optional[TranscriptTurn]:
        """Synchronously process a segment and return the first emitted TranscriptTurn if any."""
        turns = self.process_segment_many_sync(meeting_id, segment)
        return turns[0] if turns else None

    def process_segment_many_sync(self, meeting_id: str, segment: SpeechSegment) -> list[TranscriptTurn]:
        """Gate chimes, split multi-speaker transitions, transcribe, and attribute all turns."""
        if self._speaker_splitter is not None:
            sub_segments = self._speaker_splitter.split(segment)
        elif self._speech_gate is not None:
            speech_samples = self._speech_gate.filter_speech(segment.samples, segment.sample_rate)
            if speech_samples is None or speech_samples.size == 0:
                return []
            sub_segments = [
                SpeechSegment(
                    segment_id=segment.segment_id,
                    channel=segment.channel,
                    samples=speech_samples,
                    sample_rate=segment.sample_rate,
                    start_ms=segment.start_ms,
                    end_ms=segment.end_ms,
                    speech_gated=True,
                )
            ]
        else:
            sub_segments = [segment]

        emitted_turns: list[TranscriptTurn] = []
        for sub_seg in sub_segments:
            text = self._asr_engine.transcribe(sub_seg.samples, sub_seg.sample_rate).strip()
            if not text or not is_meaningful_transcript(text):
                continue

            speaker = self._speaker_manager.identify(sub_seg)
            turn_id = f"turn_{uuid.uuid4().hex[:10]}"
            audio_rel_path = ""
            if self._turn_audio_store is not None and self._turn_audio_store.enabled:
                try:
                    audio_rel_path = self._turn_audio_store.save_turn_audio(
                        meeting_id=meeting_id,
                        turn_id=turn_id,
                        samples=sub_seg.samples,
                        sample_rate=sub_seg.sample_rate,
                    )
                except Exception:
                    logger.warning(
                        "Failed to persist turn audio for %s/%s; keeping transcript text.",
                        meeting_id,
                        turn_id,
                        exc_info=True,
                    )
            turn = TranscriptTurn(
                turn_id=turn_id,
                meeting_id=meeting_id,
                channel=sub_seg.channel,
                speaker_id=speaker.speaker_id,
                speaker_name=speaker.display_name,
                speaker_role=speaker.role,
                text=text,
                start_ms=sub_seg.start_ms,
                end_ms=sub_seg.end_ms,
                audio_rel_path=audio_rel_path,
            )
            self._repo.save_turn(turn)
            self._turns_since_last_summary += 1
            self._event_bus.publish_threadsafe(
                "transcript.turn",
                {
                    "turn_id": turn.turn_id,
                    "meeting_id": turn.meeting_id,
                    "channel": turn.channel.value,
                    "speaker_id": turn.speaker_id,
                    "speaker_name": turn.speaker_name,
                    "speaker_role": turn.speaker_role,
                    "text": turn.text,
                    "start_ms": turn.start_ms,
                    "end_ms": turn.end_ms,
                    "has_audio": bool(turn.audio_rel_path),
                },
            )
            emitted_turns.append(turn)
        return emitted_turns

    async def set_audio_channels(
        self,
        enable_mic: Optional[bool] = None,
        enable_loopback: Optional[bool] = None,
        mic_device_name: Optional[str] = None,
        loopback_device_name: Optional[str] = None,
    ) -> dict:
        """Update channel toggles and optional device preferences, hot-reloading live streams."""
        from src.core.windows_audio_endpoints import normalize_device_preference

        prev_mic = self._config.audio.enable_mic
        prev_loopback = self._config.audio.enable_loopback
        prev_mic_name = self._config.audio.mic_device_name
        prev_loopback_name = self._config.audio.loopback_device_name

        next_mic = prev_mic if enable_mic is None else bool(enable_mic)
        next_loopback = prev_loopback if enable_loopback is None else bool(enable_loopback)
        next_mic_name = (
            prev_mic_name if mic_device_name is None else normalize_device_preference(mic_device_name)
        )
        next_loopback_name = (
            prev_loopback_name
            if loopback_device_name is None
            else normalize_device_preference(loopback_device_name)
        )

        self._config.audio.enable_mic = next_mic
        self._config.audio.enable_loopback = next_loopback
        self._config.audio.mic_device_name = next_mic_name
        self._config.audio.loopback_device_name = next_loopback_name

        session = self._active_session
        devices_changed = (prev_mic_name != next_mic_name) or (prev_loopback_name != next_loopback_name)
        if session is not None and session.status == MeetingStatus.RUNNING:
            if devices_changed and hasattr(self._audio_source, "reload_devices"):
                try:
                    self._audio_source.reload_devices(
                        mic_device_name=next_mic_name,
                        loopback_device_name=next_loopback_name,
                    )
                except Exception:
                    self._config.audio.enable_mic = prev_mic
                    self._config.audio.enable_loopback = prev_loopback
                    self._config.audio.mic_device_name = prev_mic_name
                    self._config.audio.loopback_device_name = prev_loopback_name
                    raise
                for seg in self._vad.flush_channel(AudioChannel.REMOTE_LOOPBACK):
                    self._segment_queue.put(seg)
            else:
                toggles = (
                    (AudioChannel.LOCAL_MIC, prev_mic, next_mic),
                    (AudioChannel.REMOTE_LOOPBACK, prev_loopback, next_loopback),
                )
                for channel, prev_val, next_val in toggles:
                    if prev_val == next_val:
                        continue
                    if hasattr(self._audio_source, "set_channel_enabled"):
                        try:
                            self._audio_source.set_channel_enabled(channel, next_val)
                        except Exception:
                            if channel == AudioChannel.LOCAL_MIC:
                                self._config.audio.enable_mic = prev_val
                            else:
                                self._config.audio.enable_loopback = prev_val
                            raise
                    if not next_val:
                        for seg in self._vad.flush_channel(channel):
                            self._segment_queue.put(seg)
                        with self._level_lock:
                            self._channel_rms[channel.value] = 0.0

            with self._level_lock:
                level_payload = {
                    "meeting_id": session.meeting_id,
                    "local_rms": round(self._channel_rms[AudioChannel.LOCAL_MIC.value], 5),
                    "remote_rms": round(self._channel_rms[AudioChannel.REMOTE_LOOPBACK.value], 5),
                    "threshold": self._config.audio.vad_energy_threshold,
                }
            await self._event_bus.publish("audio.level", level_payload)
            await self._event_bus.publish(
                "audio.channels",
                {
                    "meeting_id": session.meeting_id,
                    "enable_mic": self._config.audio.enable_mic,
                    "enable_loopback": self._config.audio.enable_loopback,
                    "audio_devices": getattr(self._audio_source, "active_devices", {}),
                },
            )
            warning = getattr(self._audio_source, "last_warning", "")
            if warning:
                await self._event_bus.publish(
                    "pipeline.error",
                    {"meeting_id": session.meeting_id, "message": warning},
                )

        return {
            "enable_mic": self._config.audio.enable_mic,
            "enable_loopback": self._config.audio.enable_loopback,
            "mic_device_name": self._config.audio.mic_device_name,
            "loopback_device_name": self._config.audio.loopback_device_name,
            "audio_devices": getattr(self._audio_source, "active_devices", {}),
        }

    def _on_audio_devices_changed(self, devices: dict[str, str], warning: str) -> None:
        session = self._active_session
        if session is None or session.status != MeetingStatus.RUNNING:
            return
        for seg in self._vad.flush_channel(AudioChannel.REMOTE_LOOPBACK):
            self._segment_queue.put(seg)
        self._event_bus.publish_threadsafe(
            "audio.channels",
            {
                "meeting_id": session.meeting_id,
                "enable_mic": self._config.audio.enable_mic,
                "enable_loopback": self._config.audio.enable_loopback,
                "audio_devices": devices,
            },
        )
        if warning:
            self._event_bus.publish_threadsafe(
                "pipeline.error",
                {"meeting_id": session.meeting_id, "message": warning},
            )

    def _on_audio_chunk(self, chunk: AudioChunk) -> None:
        if chunk.channel == AudioChannel.LOCAL_MIC and not self._config.audio.enable_mic:
            return
        if chunk.channel == AudioChannel.REMOTE_LOOPBACK and not self._config.audio.enable_loopback:
            return
        with self._tap_lock:
            taps = list(self._chunk_taps.values())
        for tap in taps:
            try:
                tap(chunk)
            except Exception:
                logger.debug("Chunk tap observer failed", exc_info=True)
        now = time.monotonic()
        emit_payload: Optional[dict] = None
        with self._level_lock:
            key = chunk.channel.value
            # Keep short peak-hold decay so speech spikes stay visible between 350ms UI ticks.
            prev = self._channel_rms.get(key, 0.0)
            self._channel_rms[key] = max(chunk.rms_energy, prev * 0.5)
            if now - self._last_level_emit_ts >= 0.35:
                self._last_level_emit_ts = now
                session = self._active_session
                if session is not None:
                    emit_payload = {
                        "meeting_id": session.meeting_id,
                        "local_rms": round(self._channel_rms[AudioChannel.LOCAL_MIC.value], 5),
                        "remote_rms": round(self._channel_rms[AudioChannel.REMOTE_LOOPBACK.value], 5),
                        "threshold": self._config.audio.vad_energy_threshold,
                    }
        if emit_payload is not None:
            self._event_bus.publish_threadsafe("audio.level", emit_payload)

        for seg in self._vad.push(chunk):
            self._segment_queue.put(seg)

    def _worker_loop(self, meeting_id: str) -> None:
        while True:
            seg = self._segment_queue.get()
            if seg is None:
                break
            try:
                self.process_segment_many_sync(meeting_id, seg)
            except Exception as exc:
                logger.exception("Failed processing speech segment %s", seg.segment_id)
                self._event_bus.publish_threadsafe(
                    "pipeline.error",
                    {
                        "meeting_id": meeting_id,
                        "segment_id": seg.segment_id,
                        "message": f"语音处理异常: {exc}",
                    },
                )

    async def _idle_flush_loop(self, meeting_id: str) -> None:
        """Periodically flush WASAPI loopback buffers that pause callbacks during silence."""
        try:
            while True:
                await asyncio.sleep(0.25)
                if self._active_session is None or self._active_session.meeting_id != meeting_id:
                    break
                for seg in self._vad.flush_idle_channels():
                    self._segment_queue.put(seg)

                now = time.monotonic()
                decay_payload: Optional[dict] = None
                with self._level_lock:
                    if now - self._last_level_emit_ts >= 0.50:
                        local_v = self._channel_rms[AudioChannel.LOCAL_MIC.value] * 0.4
                        remote_v = self._channel_rms[AudioChannel.REMOTE_LOOPBACK.value] * 0.4
                        self._channel_rms[AudioChannel.LOCAL_MIC.value] = 0.0 if local_v < 0.0005 else local_v
                        self._channel_rms[AudioChannel.REMOTE_LOOPBACK.value] = 0.0 if remote_v < 0.0005 else remote_v
                        self._last_level_emit_ts = now
                        decay_payload = {
                            "meeting_id": meeting_id,
                            "local_rms": round(self._channel_rms[AudioChannel.LOCAL_MIC.value], 5),
                            "remote_rms": round(self._channel_rms[AudioChannel.REMOTE_LOOPBACK.value], 5),
                            "threshold": self._config.audio.vad_energy_threshold,
                        }
                if decay_payload is not None:
                    await self._event_bus.publish("audio.level", decay_payload)
        except asyncio.CancelledError:
            return

    async def _run_incremental_summary_once(self, meeting_id: str) -> Optional[MeetingSummary]:
        """Run incremental summarization once and publish update event when content changes."""
        summary = await self._summarizer.generate_incremental(meeting_id)
        changed = summary.content_markdown != self._last_summary_text
        self._last_summary_text = summary.content_markdown
        self._last_summary_time = time.monotonic()
        self._turns_since_last_summary = 0
        if changed:
            await self._event_bus.publish(
                "summary.updated",
                {
                    "meeting_id": meeting_id,
                    "is_incremental": True,
                    "content_markdown": summary.content_markdown,
                    "model_used": summary.model_used,
                    "provider_used": summary.provider_used,
                    "turn_count_covered": summary.turn_count_covered,
                },
            )
        return summary

    async def _flush_final_incremental_summary(self, meeting_id: str) -> None:
        """Run one final incremental summary upon stopping when enabled and turns exist."""
        if not self._config.llm.enable_incremental_summary:
            return
        profile = self._config.get_active_llm_profile()
        if not profile.api_key.strip():
            return
        turns = self._repo.list_turns(meeting_id)
        if not any(t.text.strip() for t in turns):
            return
        try:
            await self._run_incremental_summary_once(meeting_id)
        except Exception as exc:
            logger.exception("Final incremental summary failed on stop for meeting=%s", meeting_id)
            await self._event_bus.publish(
                "pipeline.error",
                {
                    "meeting_id": meeting_id,
                    "message": f"结束监听时最后一次增量纪要生成失败: {exc}",
                },
            )

    async def _auto_summary_loop(self, meeting_id: str) -> None:
        try:
            while True:
                await asyncio.sleep(5)
                if self._active_session is None or self._active_session.meeting_id != meeting_id:
                    break
                if not self._config.llm.enable_incremental_summary:
                    continue
                interval = max(15, self._config.llm.summary_interval_seconds)
                min_turns = max(1, self._config.llm.summary_min_new_turns)
                elapsed = time.monotonic() - self._last_summary_time
                if elapsed < interval or self._turns_since_last_summary < min_turns:
                    continue

                profile = self._config.get_active_llm_profile()
                if not profile.api_key.strip():
                    continue

                try:
                    await self._run_incremental_summary_once(meeting_id)
                except Exception:
                    logger.exception("Incremental auto-summary failed for meeting=%s", meeting_id)
        except asyncio.CancelledError:
            return
