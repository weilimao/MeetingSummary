"""Dedicated remote-only continuous listener and AI quick-answer stream orchestrator."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import logging
import queue
import threading
import time
from typing import AsyncIterator, Callable, Literal, Optional
import uuid

from src.core.audio_capture import create_audio_source
from src.core.meeting_exporter import split_latest_summaries
from src.core.meeting_pipeline import MeetingPipeline
from src.core.speech_gate import SileroSpeechGate, is_meaningful_transcript
from src.core.vad_segmenter import DualChannelVadSegmenter
from src.shared.config import AppConfig, AudioConfig
from src.shared.event_bus import EventBus
from src.shared.interfaces import ASREngine, AudioSource, LLMProvider, StorageRepo
from src.shared.models import AudioChannel, AudioChunk, SpeechSegment

logger = logging.getLogger(__name__)

QUICK_ANSWER_TAP_KEY = "quick_answer"

QUICK_ANSWER_SYSTEM_PROMPT = """你是实时沟通与会议场景下的「AI 快速回答助手」。用户正在收听远程参会人或对方的发言，希望你**第一时间给出可直接开口复述或复制发送的回答文案**。

请严格遵守以下输出规范：
1. **外语先译后答**：若对方原话包含英文、日文等非中文内容，先用一行 `> **译文**：...` 给出准确简明的中文翻译；若原话本身是中文，则不要多余重复翻译，直接开始回答。
2. **结构精炼、可直接照念**：
   - **推荐回复文案**：用自然、专业、高情商的第一人称口语/书面语写出可直接复述或发送的回复。
   - **关键要点补充**（按需 2~3 条）：给出核心论据、边界提醒或可追问的反问点。
3. 若提供了【当前会议背景】，优先依据会议中已经讨论的结论、排期、数据或分工来拟定回复；若未提供会议背景或背景未涉及，则基于通用专业知识快速作答。
4. 禁止空洞寒暄或冗长铺垫，确保用户扫一眼即可脱口而出。"""


def build_quick_answer_system_prompt(role_name: str = "", role_prompt: str = "") -> str:
    """Build system prompt incorporating optional user-defined role persona & instructions."""
    clean_name = role_name.strip()
    clean_prompt = role_prompt.strip()
    if not clean_name and not clean_prompt:
        return QUICK_ANSWER_SYSTEM_PROMPT

    role_lines = ["\n\n【用户设定的当前角色定位（请严格代入该视角作答）】"]
    if clean_name:
        role_lines.append(f"- 你的身份/角色定位：{clean_name}")
    if clean_prompt:
        role_lines.append(f"- 角色背景与回答偏好：{clean_prompt}")
    role_lines.append(
        "- 要求：严格站在上述角色定位的专业背景、立场与表达习惯下，用第一人称拟定「推荐回复文案」与「关键要点补充」，切勿脱离角色设定泛泛而谈。"
    )
    return QUICK_ANSWER_SYSTEM_PROMPT + "\n".join(role_lines)


def _build_remote_only_audio_config(base: AudioConfig) -> AudioConfig:
    """Clone AudioConfig with local mic disabled and remote loopback enabled."""
    return base.model_copy(update={"enable_mic": False, "enable_loopback": True})


class QuickAnswerListener:
    """Continuously captures remote loopback audio, segments speech via VAD, and emits transcripts."""

    def __init__(
        self,
        config: AppConfig,
        asr_engine: ASREngine,
        event_bus: EventBus,
        pipeline: Optional[MeetingPipeline] = None,
        speech_gate: Optional[SileroSpeechGate] = None,
        loopback_source_factory: Optional[Callable[[AudioConfig], AudioSource]] = None,
    ) -> None:
        self._config = config
        self._asr_engine = asr_engine
        self._event_bus = event_bus
        self._pipeline = pipeline
        self._speech_gate = speech_gate
        self._source_factory = loopback_source_factory or (
            lambda audio_cfg: create_audio_source(
                audio_cfg,
                on_devices_changed=self._on_standalone_devices_changed,
            )
        )

        self._lock = threading.Lock()
        self._listening = False
        self._mode: Optional[str] = None
        self._standalone_source: Optional[AudioSource] = None
        self._vad = DualChannelVadSegmenter(_build_remote_only_audio_config(config.audio))
        self._segment_queue: queue.Queue[Optional[SpeechSegment]] = queue.Queue()
        self._worker_thread: Optional[threading.Thread] = None
        self._idle_task: Optional[asyncio.Task] = None
        self._level_lock = threading.Lock()
        self._remote_rms = 0.0
        self._last_level_emit_ts = 0.0

    @property
    def is_listening(self) -> bool:
        with self._lock:
            return self._listening

    def get_status(self) -> dict:
        with self._lock:
            devices = (
                getattr(self._standalone_source, "active_devices", {})
                if self._standalone_source is not None
                else {}
            )
            return {
                "listening": self._listening,
                "mode": self._mode,
                "audio_devices": devices,
            }

    def set_asr_engine(self, asr_engine: ASREngine) -> None:
        self._asr_engine = asr_engine

    def set_speech_gate(self, speech_gate: Optional[SileroSpeechGate]) -> None:
        self._speech_gate = speech_gate

    async def start(self) -> dict:
        """Start continuous remote-only loopback listening via pipeline tap or standalone WASAPI."""
        with self._lock:
            if self._listening:
                return self.get_status()

            self._vad = DualChannelVadSegmenter(_build_remote_only_audio_config(self._config.audio))
            self._vad.reset()
            with self._level_lock:
                self._remote_rms = 0.0
                self._last_level_emit_ts = 0.0

            while not self._segment_queue.empty():
                try:
                    self._segment_queue.get_nowait()
                except queue.Empty:
                    break

            self._event_bus.bind_loop(asyncio.get_running_loop())
            self._listening = True
            self._worker_thread = threading.Thread(
                target=self._worker_loop,
                name="txhy-quick-answer-worker",
                daemon=True,
            )
            self._worker_thread.start()

            try:
                if (
                    self._pipeline is not None
                    and self._pipeline.is_capturing_channel(AudioChannel.REMOTE_LOOPBACK)
                ):
                    self._mode = "pipeline_tap"
                    self._standalone_source = None
                    self._pipeline.add_chunk_tap(QUICK_ANSWER_TAP_KEY, self._on_audio_chunk)
                else:
                    src = self._source_factory(_build_remote_only_audio_config(self._config.audio))
                    src.start(self._on_audio_chunk)
                    self._standalone_source = src
                    self._mode = "standalone_stream"
            except Exception:
                self._listening = False
                self._mode = None
                self._standalone_source = None
                self._segment_queue.put(None)
                raise

        self._idle_task = asyncio.create_task(self._idle_flush_loop())
        status = self.get_status()
        initial_warning = (
            getattr(self._standalone_source, "last_warning", "")
            if self._standalone_source is not None
            else ""
        )
        if initial_warning:
            status["error"] = initial_warning
        await self._event_bus.publish("quick_answer.status", status)
        return status

    async def stop(self) -> dict:
        """Stop remote listening, flush pending speech segments, and release audio resources."""
        with self._lock:
            if not self._listening:
                return self.get_status()
            self._listening = False
            mode = self._mode
            source = self._standalone_source
            self._mode = None
            self._standalone_source = None

        if self._idle_task is not None:
            self._idle_task.cancel()
            try:
                await self._idle_task
            except asyncio.CancelledError:
                pass
            self._idle_task = None

        if mode == "pipeline_tap" and self._pipeline is not None:
            self._pipeline.remove_chunk_tap(QUICK_ANSWER_TAP_KEY)
        if source is not None:
            try:
                source.stop()
            except Exception:
                logger.exception("Error stopping quick-answer loopback source")

        for seg in self._vad.flush_all():
            self._segment_queue.put(seg)
        self._segment_queue.put(None)

        if self._worker_thread is not None:
            await asyncio.to_thread(self._worker_thread.join, 8.0)
            self._worker_thread = None

        with self._level_lock:
            self._remote_rms = 0.0
        await self._event_bus.publish(
            "quick_answer.level",
            {"remote_rms": 0.0, "threshold": self._config.audio.vad_energy_threshold},
        )
        status = self.get_status()
        await self._event_bus.publish("quick_answer.status", status)
        return status

    def _on_standalone_devices_changed(self, devices: dict[str, str], warning: str) -> None:
        if not self._listening or self._mode != "standalone_stream":
            return
        payload: dict = {
            "listening": self._listening,
            "mode": self._mode,
            "audio_devices": devices,
        }
        if warning:
            payload["error"] = warning
        self._event_bus.publish_threadsafe("quick_answer.status", payload)

    def _on_audio_chunk(self, chunk: AudioChunk) -> None:
        if not self._listening or chunk.channel != AudioChannel.REMOTE_LOOPBACK:
            return
        now = time.monotonic()
        emit_level: Optional[float] = None
        with self._level_lock:
            self._remote_rms = max(chunk.rms_energy, self._remote_rms * 0.5)
            if now - self._last_level_emit_ts >= 0.3:
                self._last_level_emit_ts = now
                emit_level = round(self._remote_rms, 5)
        if emit_level is not None:
            self._event_bus.publish_threadsafe(
                "quick_answer.level",
                {"remote_rms": emit_level, "threshold": self._config.audio.vad_energy_threshold},
            )
        for seg in self._vad.push(chunk):
            self._segment_queue.put(seg)

    def _worker_loop(self) -> None:
        while True:
            seg = self._segment_queue.get()
            if seg is None:
                break
            try:
                self._process_segment_sync(seg)
            except Exception as exc:
                logger.exception("Quick-answer ASR failed for segment=%s", seg.segment_id)
                self._event_bus.publish_threadsafe(
                    "quick_answer.status",
                    {
                        "listening": self._listening,
                        "mode": self._mode,
                        "error": f"远程语音识别异常: {exc}",
                    },
                )

    def _process_segment_sync(self, segment: SpeechSegment) -> Optional[dict]:
        samples = segment.samples
        if self._speech_gate is not None:
            filtered = self._speech_gate.filter_speech(samples, segment.sample_rate)
            if filtered is None or filtered.size == 0:
                return None
            samples = filtered

        text = self._asr_engine.transcribe(samples, segment.sample_rate).strip()
        if not text or not is_meaningful_transcript(text):
            return None

        payload = {
            "utterance_id": f"qa_utt_{uuid.uuid4().hex[:10]}",
            "text": text,
            "start_ms": segment.start_ms,
            "end_ms": segment.end_ms,
            "duration_ms": max(0, segment.end_ms - segment.start_ms),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        self._event_bus.publish_threadsafe("quick_answer.transcript", payload)
        return payload

    async def _idle_flush_loop(self) -> None:
        """Periodically flush WASAPI loopback buffers that pause during digital silence."""
        try:
            while self._listening:
                await asyncio.sleep(0.25)
                if not self._listening:
                    break
                for seg in self._vad.flush_idle_channels():
                    self._segment_queue.put(seg)

                now = time.monotonic()
                decay_level: Optional[float] = None
                with self._level_lock:
                    if now - self._last_level_emit_ts >= 0.45:
                        decayed = self._remote_rms * 0.4
                        self._remote_rms = 0.0 if decayed < 0.0005 else decayed
                        self._last_level_emit_ts = now
                        decay_level = round(self._remote_rms, 5)
                if decay_level is not None:
                    await self._event_bus.publish(
                        "quick_answer.level",
                        {
                            "remote_rms": decay_level,
                            "threshold": self._config.audio.vad_energy_threshold,
                        },
                    )
        except asyncio.CancelledError:
            return


def _resolve_optional_meeting_context(
    repo: StorageRepo,
    meeting_id: Optional[str],
    source_kind: Literal["turns", "final", "incremental"],
) -> str:
    """Build optional meeting context block with automatic fallback to turns."""
    cleaned_id = (meeting_id or "").strip()
    if not cleaned_id:
        return ""
    meeting = repo.get_meeting(cleaned_id)
    if meeting is None:
        return ""

    if source_kind in ("final", "incremental"):
        latest_final, latest_inc = split_latest_summaries(repo.list_summaries(cleaned_id))
        chosen = latest_final if source_kind == "final" else latest_inc
        if chosen is not None and chosen.content_markdown.strip():
            label = "完整会议纪要" if source_kind == "final" else "实时增量纪要"
            return (
                f"【当前会议背景（{meeting.title} · {label}）】\n"
                f"{chosen.content_markdown.strip()}\n\n"
            )

    turns = [t for t in repo.list_turns(cleaned_id) if t.text.strip()]
    if not turns:
        return ""
    dialogue = "\n".join(t.format_for_llm() for t in turns[-80:])
    return f"【当前会议背景（{meeting.title} · 近期逐字稿）】\n{dialogue}\n\n"


async def stream_quick_answer(
    llm: LLMProvider,
    repo: StorageRepo,
    question: str,
    meeting_id: Optional[str] = None,
    include_meeting_context: bool = False,
    source_kind: Literal["turns", "final", "incremental"] = "turns",
    response_style: Literal["concise", "detailed"] = "concise",
    role_name: str = "",
    role_prompt: str = "",
) -> AsyncIterator[str]:
    """Stream AI quick-answer copy grounded in remote speech, custom role, and optional meeting context."""
    cleaned = question.strip()
    if not cleaned:
        raise ValueError("提问内容不能为空。")

    system_prompt = build_quick_answer_system_prompt(role_name=role_name, role_prompt=role_prompt)
    context_block = (
        _resolve_optional_meeting_context(repo, meeting_id, source_kind)
        if include_meeting_context
        else ""
    )
    style_hint = (
        "请保持回答短小精悍（推荐回复文案尽量控制在 3~5 句话内），便于立即开口复述。"
        if response_style == "concise"
        else "请给出完整详细的回答文案与结构化要点，覆盖背景、方案与注意事项。"
    )
    user_prompt = (
        f"{context_block}"
        f"【对方/远程刚说的内容】\n{cleaned}\n\n"
        f"【输出要求】\n{style_hint}"
    )
    async for delta in llm.stream_complete(system_prompt, user_prompt):
        yield delta
