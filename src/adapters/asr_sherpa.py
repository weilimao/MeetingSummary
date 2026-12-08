"""Lightweight GPU-free ONNX ASR adapter powered by sherpa-onnx (SenseVoiceSmall)."""

from __future__ import annotations

import logging
import threading
from typing import Any
import numpy as np

from src.core.speech_gate import is_meaningful_transcript, is_non_speech_event
from src.shared.config import ASRConfig
from src.shared.languages import (
    contains_disallowed_script,
    extract_lang_code,
    get_language_preset,
)
from src.shared.model_manager import resolve_sensevoice_paths

logger = logging.getLogger(__name__)


class SherpaOnnxASREngine:
    """Thread-safe lazy SenseVoice ONNX recognizer supporting single and mixed languages on CPU."""

    def __init__(self, config: ASRConfig) -> None:
        self._config = config
        self._lock = threading.Lock()
        self._recognizers: dict[str, Any] = {}

    def _get_recognizer(self, lang_code: str) -> Any:
        if lang_code in self._recognizers:
            return self._recognizers[lang_code]

        with self._lock:
            if lang_code in self._recognizers:
                return self._recognizers[lang_code]

            model_path, tokens_path = resolve_sensevoice_paths(self._config.sherpa_model_dir)
            if not model_path.is_file() or not tokens_path.is_file():
                raise FileNotFoundError(
                    f"未找到本地离线 ASR 模型文件: {model_path} / {tokens_path}。"
                    "请在界面「API & 声纹库」点击一键下载模型，或手动放入 models/ 目录。"
                )

            import sherpa_onnx

            logger.info(
                "Loading sherpa-onnx SenseVoice model=%s lang=%s threads=%d",
                model_path,
                lang_code,
                self._config.sherpa_num_threads,
            )
            rec = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                model=str(model_path),
                tokens=str(tokens_path),
                use_itn=True,
                language=lang_code,
                num_threads=self._config.sherpa_num_threads,
                debug=False,
            )
            self._recognizers[lang_code] = rec
            return rec

    def _decode(self, recognizer: Any, samples: np.ndarray, sample_rate: int) -> tuple[str, str, str]:
        audio = np.asarray(samples, dtype=np.float32).reshape(-1)
        with self._lock:
            stream = recognizer.create_stream()
            stream.accept_waveform(sample_rate, audio)
            recognizer.decode_stream(stream)
            result = stream.result
            return (
                str(getattr(result, "text", "")).strip(),
                extract_lang_code(str(getattr(result, "lang", ""))),
                str(getattr(result, "event", "")).strip(),
            )

    def transcribe(self, samples: np.ndarray, sample_rate: int) -> str:
        """Transcribe a 16kHz mono float32 speech segment with language-mode and noise guards."""
        if samples.size == 0:
            return ""
        if sample_rate != 16000:
            raise ValueError(f"SherpaOnnxASREngine requires 16000Hz audio, got {sample_rate}Hz")

        preset = get_language_preset(self._config.sherpa_language)
        primary_rec = self._get_recognizer(preset.sherpa_lang)
        text, detected_lang, event_tag = self._decode(primary_rec, samples, sample_rate)

        if is_non_speech_event(event_tag, text):
            return ""

        disallowed_lang = bool(detected_lang and detected_lang not in preset.allowed_langs)
        disallowed_script = contains_disallowed_script(text, preset.allowed_langs)

        if disallowed_lang or disallowed_script:
            if preset.mode == "mixed" and preset.primary_fallback and preset.primary_fallback != preset.sherpa_lang:
                fallback_rec = self._get_recognizer(preset.primary_fallback)
                fb_text, _fb_lang, fb_event = self._decode(fallback_rec, samples, sample_rate)
                if is_non_speech_event(fb_event, fb_text) or contains_disallowed_script(fb_text, preset.allowed_langs):
                    return ""
                text = fb_text
            else:
                return ""

        if not is_meaningful_transcript(text):
            return ""
        return text
