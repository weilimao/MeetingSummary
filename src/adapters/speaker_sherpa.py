"""Lightweight GPU-free speaker embedding extractor powered by sherpa-onnx (3D-Speaker CAM++)."""

from __future__ import annotations

import logging
from pathlib import Path
import threading
from typing import Any, Optional
import numpy as np

from src.shared.config import SpeakerConfig

logger = logging.getLogger(__name__)


class SherpaOnnxEmbeddingEngine:
    """Extracts L2-normalized speaker embeddings on CPU via sherpa-onnx ONNX Runtime."""

    def __init__(self, config: SpeakerConfig) -> None:
        self._config = config
        self._lock = threading.Lock()
        self._extractor: Any = None

    def _ensure_loaded(self) -> Optional[Any]:
        if self._extractor is not None:
            return self._extractor

        with self._lock:
            if self._extractor is not None:
                return self._extractor

            model_path = Path(self._config.sherpa_speaker_model)
            if not model_path.is_file():
                logger.warning(
                    "Speaker embedding ONNX model not found at %s; falling back to single remote speaker.",
                    model_path,
                )
                return None

            import sherpa_onnx

            cfg = sherpa_onnx.SpeakerEmbeddingExtractorConfig(
                model=str(model_path),
                num_threads=self._config.sherpa_num_threads,
                debug=False,
                provider="cpu",
            )
            if not cfg.validate():
                raise ValueError(f"Invalid sherpa-onnx speaker config for model: {model_path}")

            logger.info("Loading sherpa-onnx speaker embedding model=%s", model_path)
            self._extractor = sherpa_onnx.SpeakerEmbeddingExtractor(cfg)
            return self._extractor

    def extract_embedding(self, samples: np.ndarray, sample_rate: int) -> Optional[np.ndarray]:
        """Extract normalized float32 speaker embedding from 16kHz mono float32 audio."""
        if samples.size == 0:
            return None
        if sample_rate != 16000:
            raise ValueError(f"SherpaOnnxEmbeddingEngine requires 16000Hz audio, got {sample_rate}Hz")

        extractor = self._ensure_loaded()
        if extractor is None:
            return None

        audio = np.asarray(samples, dtype=np.float32).reshape(-1)
        # Remove DC offset and gently stabilize loudness so whispers vs shouts yield consistent features.
        audio = audio - float(np.mean(audio))
        rms = float(np.sqrt(np.mean(audio * audio)))
        if rms > 1e-4:
            gain = min(8.0, max(0.25, 0.08 / rms))
            audio = np.clip(audio * gain, -0.98, 0.98).astype(np.float32)

        with self._lock:
            stream = extractor.create_stream()
            stream.accept_waveform(sample_rate=sample_rate, waveform=audio)
            stream.input_finished()
            if not extractor.is_ready(stream):
                return None
            raw_vec = extractor.compute(stream)

        vec = np.asarray(raw_vec, dtype=np.float32).reshape(-1)
        norm = float(np.linalg.norm(vec))
        if norm <= 1e-12:
            return None
        return (vec / norm).astype(np.float32)
