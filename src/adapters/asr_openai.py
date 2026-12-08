"""OpenAI-compatible cloud ASR adapter (e.g., SiliconFlow SenseVoiceSmall / Groq / OpenAI)."""

from __future__ import annotations

import io
import logging
import wave
import httpx
import numpy as np

from src.core.speech_gate import is_meaningful_transcript
from src.shared.config import ASRConfig
from src.shared.languages import get_language_preset

logger = logging.getLogger(__name__)


def float32_to_wav_bytes(samples: np.ndarray, sample_rate: int) -> bytes:
    """Encode float32 [-1.0, 1.0] mono samples into in-memory 16-bit PCM WAV bytes."""
    clipped = np.clip(samples, -1.0, 1.0)
    int16_pcm = (clipped * 32767.0).astype(np.int16)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(int16_pcm.tobytes())
    return buf.getvalue()


class OpenAICompatibleASREngine:
    """Calls POST {base_url}/audio/transcriptions synchronously for segmented speech."""

    def __init__(self, config: ASRConfig, timeout_seconds: float = 30.0) -> None:
        self._config = config
        self._timeout = timeout_seconds

    def transcribe(self, samples: np.ndarray, sample_rate: int) -> str:
        """Send an in-memory WAV segment to an OpenAI-compatible transcription endpoint."""
        if samples.size == 0:
            return ""
        if not self._config.openai_api_key.strip():
            raise ValueError("Cloud ASR API key is not configured.")

        wav_bytes = float32_to_wav_bytes(samples, sample_rate)
        base_url = self._config.openai_base_url.rstrip("/")
        url = f"{base_url}/audio/transcriptions"
        headers = {"Authorization": f"Bearer {self._config.openai_api_key.strip()}"}
        files = {"file": ("segment.wav", wav_bytes, "audio/wav")}
        preset = get_language_preset(self._config.sherpa_language)
        data: dict[str, str] = {"model": self._config.openai_model}
        if preset.openai_lang:
            data["language"] = preset.openai_lang
        prompt_parts = [p for p in (preset.openai_prompt, self._config.hotwords.strip()) if p]
        if prompt_parts:
            data["prompt"] = " ".join(prompt_parts)

        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(url, headers=headers, files=files, data=data)
            resp.raise_for_status()
            payload = resp.json()

        text = str(payload.get("text", "")).strip()
        return text if is_meaningful_transcript(text) else ""
