"""On-demand audio question recorder supporting live pipeline tap and standalone WASAPI capture."""

from __future__ import annotations

import logging
import sys
import threading
import time
from typing import Any, Optional
import numpy as np

from src.core.audio_capture import create_audio_source, pcm16_to_mono_float32, resolve_default_wasapi_loopback
from src.core.meeting_pipeline import MeetingPipeline
from src.core.speech_gate import SileroSpeechGate, is_meaningful_transcript
from src.shared.config import AudioConfig
from src.shared.interfaces import ASREngine, AudioSource
from src.shared.models import AudioChannel, AudioChunk

logger = logging.getLogger(__name__)


class QaVoiceRecorder:
    """Captures a short remote/local spoken question and transcribes it via the active ASR engine."""

    def __init__(
        self,
        target_sample_rate: int = 16000,
        max_duration_seconds: float = 45.0,
    ) -> None:
        self._target_sample_rate = target_sample_rate
        self._max_samples = int(max(5.0, max_duration_seconds) * target_sample_rate)
        self._lock = threading.Lock()
        self._recording = False
        self._channel = AudioChannel.REMOTE_LOOPBACK
        self._mode: Optional[str] = None
        self._pipeline: Optional[MeetingPipeline] = None
        self._chunks: list[np.ndarray] = []
        self._total_samples = 0
        self._started_at = 0.0
        self._pa: Any = None
        self._stream: Any = None
        self._audio_source: Optional[AudioSource] = None

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    def start(
        self,
        pipeline: Optional[MeetingPipeline] = None,
        channel: AudioChannel = AudioChannel.REMOTE_LOOPBACK,
    ) -> dict:
        """Begin buffering audio for a spoken Q&A question."""
        with self._lock:
            if self._recording:
                raise RuntimeError("语音提问正在录音中，请先停止当前录音。")
            self._chunks.clear()
            self._total_samples = 0
            self._channel = channel
            self._started_at = time.monotonic()
            self._pipeline = pipeline

            if pipeline is not None and pipeline.is_capturing_channel(channel):
                self._mode = "tap"
                self._recording = True
                pipeline.set_chunk_tap(self._on_tap_chunk)
                return {
                    "recording": True,
                    "channel": channel.value,
                    "mode": "pipeline_tap",
                }

            self._open_standalone_stream(channel)
            self._mode = "stream"
            self._recording = True
            return {
                "recording": True,
                "channel": channel.value,
                "mode": "standalone_stream",
            }

    def stop_and_transcribe(
        self,
        asr_engine: ASREngine,
        speech_gate: Optional[SileroSpeechGate] = None,
    ) -> dict:
        """Stop capturing, filter non-speech noise, and return recognized question text."""
        samples, elapsed_ms, channel_value = self._stop_and_collect()
        audio_ms = int(round(samples.size * 1000 / self._target_sample_rate))
        duration_ms = max(audio_ms, elapsed_ms if samples.size > 0 else 0)

        if samples.size == 0 or audio_ms < 250:
            return {
                "text": "",
                "channel": channel_value,
                "duration_ms": duration_ms,
                "empty_reason": "未捕获到有效远程音频，请确认对方正在说话后重试。",
            }

        gated = samples
        if speech_gate is not None:
            filtered = speech_gate.filter_speech(samples, self._target_sample_rate)
            if filtered is None or filtered.size == 0:
                return {
                    "text": "",
                    "channel": channel_value,
                    "duration_ms": duration_ms,
                    "empty_reason": "仅检测到静音或系统提示音，未识别到有效人声提问。",
                }
            gated = filtered

        text = asr_engine.transcribe(gated, self._target_sample_rate).strip()
        if not text or not is_meaningful_transcript(text):
            return {
                "text": "",
                "channel": channel_value,
                "duration_ms": duration_ms,
                "empty_reason": "未识别到清晰文字，请重试或直接输入提问。",
            }

        return {
            "text": text,
            "channel": channel_value,
            "duration_ms": duration_ms,
            "empty_reason": "",
        }

    def cancel(self) -> None:
        """Abort active voice recording and release hardware resources."""
        self._stop_and_collect()

    def _stop_and_collect(self) -> tuple[np.ndarray, int, str]:
        with self._lock:
            if not self._recording and not self._chunks and self._stream is None:
                raise RuntimeError("当前未开启语音提问录音。")
            self._recording = False
            mode = self._mode
            pipeline = self._pipeline
            channel_value = self._channel.value
            elapsed_ms = int(round((time.monotonic() - self._started_at) * 1000))
            collected = list(self._chunks)
            self._chunks.clear()
            self._total_samples = 0
            self._mode = None
            self._pipeline = None
            stream = self._stream
            pa = self._pa
            audio_source = self._audio_source
            self._stream = None
            self._pa = None
            self._audio_source = None

        if mode == "tap" and pipeline is not None:
            pipeline.set_chunk_tap(None)
        if audio_source is not None:
            try:
                audio_source.stop()
            except Exception:
                logger.exception("Error stopping standalone QA audio source")
        if stream is not None:
            try:
                if stream.is_active():
                    stream.stop_stream()
                stream.close()
            except Exception:
                logger.exception("Error closing QA voice stream")
        if pa is not None:
            try:
                pa.terminate()
            except Exception:
                logger.exception("Error terminating QA PyAudio")

        merged = np.concatenate(collected) if collected else np.empty(0, dtype=np.float32)
        return merged, elapsed_ms, channel_value

    def _on_tap_chunk(self, chunk: AudioChunk) -> None:
        with self._lock:
            if not self._recording or chunk.channel != self._channel:
                return
            self._append_locked(chunk.samples)

    def _append_locked(self, samples: np.ndarray) -> None:
        if samples.size == 0:
            return
        remaining = self._max_samples - self._total_samples
        if remaining <= 0:
            return
        piece = samples[:remaining] if samples.size > remaining else samples
        self._chunks.append(piece.astype(np.float32, copy=False))
        self._total_samples += int(piece.size)

    def _open_standalone_stream(self, channel: AudioChannel) -> None:
        if sys.platform != "win32":
            cfg = AudioConfig(
                target_sample_rate=self._target_sample_rate,
                chunk_ms=100,
                enable_mic=(channel == AudioChannel.LOCAL_MIC),
                enable_loopback=(channel == AudioChannel.REMOTE_LOOPBACK),
            )
            src = create_audio_source(cfg)
            src.start(self._on_tap_chunk)
            self._audio_source = src
            return

        import pyaudiowpatch as pyaudio

        pa = pyaudio.PyAudio()
        try:
            wasapi_info = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
            if channel == AudioChannel.REMOTE_LOOPBACK:
                device_info = resolve_default_wasapi_loopback(pa, wasapi_info)
                if device_info is None:
                    raise RuntimeError("未检测到系统扬声器 Loopback 设备，无法监听远程提问。")
            else:
                mic_idx = wasapi_info.get("defaultInputDevice", -1)
                if mic_idx is None or mic_idx < 0:
                    raise RuntimeError("未检测到默认麦克风设备。")
                device_info = pa.get_device_info_by_index(mic_idx)

            src_rate = int(device_info["defaultSampleRate"])
            src_channels = max(1, int(device_info["maxInputChannels"]))
            frames_per_buffer = max(256, int(src_rate * 0.1))

            def callback(in_data: bytes, _frame_count: int, _time_info: dict, _status: int) -> tuple[None, int]:
                samples = pcm16_to_mono_float32(
                    in_data,
                    channels=src_channels,
                    src_sample_rate=src_rate,
                    target_sample_rate=self._target_sample_rate,
                )
                with self._lock:
                    if not self._recording:
                        return (None, pyaudio.paComplete)
                    self._append_locked(samples)
                return (None, pyaudio.paContinue)

            stream = pa.open(
                format=pyaudio.paInt16,
                channels=src_channels,
                rate=src_rate,
                input=True,
                input_device_index=int(device_info["index"]),
                frames_per_buffer=frames_per_buffer,
                stream_callback=callback,
            )
            stream.start_stream()
            self._pa = pa
            self._stream = stream
        except Exception:
            try:
                pa.terminate()
            except Exception:
                pass
            raise
