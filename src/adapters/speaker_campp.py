"""CAM++ speaker embedding adapter for Chinese speaker diarization and verification."""

from __future__ import annotations

import logging
import threading
from typing import Any, Optional
import numpy as np

from src.shared.config import SpeakerConfig

logger = logging.getLogger(__name__)


class CamPlusPlusEmbeddingEngine:
    """Extracts 192-dim speaker embeddings using FunASR's CAM++ model."""

    def __init__(self, config: SpeakerConfig) -> None:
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

            device = self._resolve_device(self._config.device)
            logger.info("Loading CAM++ speaker model=%s on device=%s", self._config.campp_model, device)
            self._model = AutoModel(
                model=self._config.campp_model,
                device=device,
                disable_update=True,
            )
            return self._model

    @staticmethod
    def _resolve_device(preferred: str) -> str:
        if preferred.startswith("cuda"):
            try:
                import torch

                if torch.cuda.is_available():
                    return preferred
            except Exception:
                pass
            return "cpu"
        return preferred

    def extract_embedding(self, samples: np.ndarray, sample_rate: int) -> Optional[np.ndarray]:
        """Extract normalized float32 speaker vector from 16kHz mono float32 audio."""
        if samples.size == 0:
            return None
        if sample_rate != 16000:
            raise ValueError(f"CAM++ requires 16000Hz audio, got {sample_rate}Hz")

        model = self._ensure_loaded()
        audio = np.asarray(samples, dtype=np.float32).reshape(-1)
        with self._lock:
            results = model.generate(input=audio, disable_pbar=True)

        if not results or not isinstance(results[0], dict):
            return None
        tensor_emb = results[0].get("spk_embedding")
        if tensor_emb is None:
            return None

        if hasattr(tensor_emb, "detach"):
            vec = tensor_emb.detach().squeeze(0).cpu().numpy()
        else:
            vec = np.asarray(tensor_emb).reshape(-1)

        vec = np.asarray(vec, dtype=np.float32).reshape(-1)
        norm = float(np.linalg.norm(vec))
        if norm <= 1e-12:
            return None
        return (vec / norm).astype(np.float32)
