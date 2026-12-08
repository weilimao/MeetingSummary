"""Local FunASR transcription adapter with GPU/CPU fallback and hotword support."""

from __future__ import annotations

import logging
import threading
from typing import Any
import numpy as np

from src.shared.config import ASRConfig

logger = logging.getLogger(__name__)


class FunASREngine:
    """Thread-safe lazy loader around FunASR AutoModel."""

    def __init__(self, config: ASRConfig) -> None:
        self._config = config
        self._lock = threading.Lock()
        self._model: Any = None

    def _ensure_loaded(self) -> Any:
        if self._model is not None:
            return self._model

        with self._lock:
            if self._model is not None:
                return self._model

            from funasr import AutoModel

            target_device = self._resolve_device(self._config.device)
            logger.info(
                "Loading FunASR model=%s punc=%s on device=%s",
                self._config.funasr_model,
                self._config.funasr_punc_model,
                target_device,
            )
            kwargs: dict[str, Any] = {
                "model": self._config.funasr_model,
                "device": target_device,
                "disable_update": True,
            }
            if self._config.funasr_punc_model:
                kwargs["punc_model"] = self._config.funasr_punc_model

            self._model = AutoModel(**kwargs)
            return self._model

    @staticmethod
    def _resolve_device(preferred: str) -> str:
        if preferred.startswith("cuda"):
            try:
                import torch

                if torch.cuda.is_available():
                    return preferred
                logger.warning("CUDA requested (%s) but unavailable; falling back to cpu.", preferred)
            except Exception:
                logger.warning("Failed to probe torch CUDA; falling back to cpu.")
            return "cpu"
        return preferred

    def transcribe(self, samples: np.ndarray, sample_rate: int) -> str:
        """Transcribe a 16kHz mono float32 speech segment to punctuated text."""
        if samples.size == 0:
            return ""
        if sample_rate != 16000:
            raise ValueError(f"FunASREngine requires 16000Hz audio, got {sample_rate}Hz")

        model = self._ensure_loaded()
        audio = np.asarray(samples, dtype=np.float32).reshape(-1)
        gen_kwargs: dict[str, Any] = {"input": audio, "disable_pbar": True}
        if self._config.hotwords.strip():
            gen_kwargs["hotword"] = self._config.hotwords.strip()

        with self._lock:
            results = model.generate(**gen_kwargs)

        if not results:
            return ""
        first = results[0]
        if isinstance(first, dict):
            return str(first.get("text", "")).strip()
        return str(first).strip()
