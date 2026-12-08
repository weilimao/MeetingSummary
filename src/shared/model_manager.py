"""Local ONNX model discovery, validation, and safe archive downloader."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
import tarfile
import threading
import httpx

logger = logging.getLogger(__name__)

SENSEVOICE_INT8_ARCHIVE = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2"
SENSEVOICE_DIR_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
CAMPP_FILENAME = "3dspeaker_speech_eres2netv2_sv_zh-cn_16k-common.onnx"
SILERO_VAD_FILENAME = "silero_vad.onnx"

DEFAULT_SENSEVOICE_URLS = (
    f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{SENSEVOICE_INT8_ARCHIVE}",
)

DEFAULT_CAMPP_URLS = (
    f"https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/{CAMPP_FILENAME}",
    f"https://hf-mirror.com/csukuangfj/speaker-embedding-models/resolve/main/{CAMPP_FILENAME}",
    f"https://huggingface.co/csukuangfj/speaker-embedding-models/resolve/main/{CAMPP_FILENAME}",
)

DEFAULT_SILERO_VAD_URLS = (
    f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{SILERO_VAD_FILENAME}",
    f"https://hf-mirror.com/csukuangfj/vad/resolve/main/{SILERO_VAD_FILENAME}",
)


@dataclass(slots=True)
class ModelAssetsStatus:
    """Availability status of local ONNX models."""

    asr_ready: bool
    asr_model_path: str
    asr_tokens_path: str
    speaker_ready: bool
    speaker_model_path: str
    vad_ready: bool = False
    vad_model_path: str = ""


def resolve_sensevoice_paths(model_dir: str | Path) -> tuple[Path, Path]:
    """Locate SenseVoice ONNX file (int8 preferred) and tokens.txt inside model_dir."""
    root = Path(model_dir)
    int8_path = root / "model.int8.onnx"
    fp32_path = root / "model.onnx"
    tokens_path = root / "tokens.txt"
    model_path = int8_path if int8_path.exists() else fp32_path
    return model_path, tokens_path


def inspect_local_models(
    asr_dir: str | Path,
    speaker_model_path: str | Path,
    vad_model_path: str | Path = f"models/{SILERO_VAD_FILENAME}",
) -> ModelAssetsStatus:
    """Inspect whether local ONNX models for ASR, speaker embeddings, and Silero VAD exist."""
    asr_model, asr_tokens = resolve_sensevoice_paths(asr_dir)
    spk_path = Path(speaker_model_path)
    vad_path = Path(vad_model_path)
    return ModelAssetsStatus(
        asr_ready=asr_model.is_file() and asr_tokens.is_file(),
        asr_model_path=str(asr_model),
        asr_tokens_path=str(asr_tokens),
        speaker_ready=spk_path.is_file(),
        speaker_model_path=str(spk_path),
        vad_ready=vad_path.is_file(),
        vad_model_path=str(vad_path),
    )


def _safe_extract_tar_bz2(archive_path: Path, target_parent: Path) -> None:
    """Extract tar.bz2 safely while blocking path traversal entries."""
    resolved_root = target_parent.resolve()
    with tarfile.open(archive_path, "r:bz2") as tf:
        for member in tf.getmembers():
            member_dest = (target_parent / member.name).resolve()
            if not str(member_dest).startswith(str(resolved_root)):
                raise ValueError(f"Unsafe archive member path blocked: {member.name}")
        tf.extractall(target_parent)


def _download_with_mirrors(urls: tuple[str, ...], dest_path: Path, timeout: float = 300.0) -> Path:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_suffix(dest_path.suffix + ".part")
    last_exc: Exception | None = None

    for url in urls:
        try:
            logger.info("Downloading ONNX asset from %s -> %s", url, dest_path)
            with httpx.Client(timeout=timeout, follow_redirects=True) as client:
                with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    with part_path.open("wb") as fh:
                        for chunk in resp.iter_bytes(chunk_size=1024 * 256):
                            if chunk:
                                fh.write(chunk)
            part_path.replace(dest_path)
            return dest_path
        except Exception as exc:
            last_exc = exc
            logger.warning("Download attempt failed for %s: %s", url, exc)
            if part_path.exists():
                part_path.unlink(missing_ok=True)

    raise RuntimeError(f"Failed to download asset {dest_path.name}: {last_exc}")


class ModelDownloadManager:
    """Coordinates background download of missing local ONNX models."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.downloading = False
        self.last_error: str | None = None

    def download_missing(
        self,
        asr_dir: str | Path,
        speaker_model_path: str | Path,
        vad_model_path: str | Path = f"models/{SILERO_VAD_FILENAME}",
        asr_urls: tuple[str, ...] = DEFAULT_SENSEVOICE_URLS,
        speaker_urls: tuple[str, ...] = DEFAULT_CAMPP_URLS,
        vad_urls: tuple[str, ...] = DEFAULT_SILERO_VAD_URLS,
    ) -> ModelAssetsStatus:
        """Download any missing ONNX ASR, speaker embedding, or Silero VAD models synchronously."""
        with self._lock:
            if self.downloading:
                raise RuntimeError("Model download is already in progress.")
            self.downloading = True
            self.last_error = None

        try:
            status = inspect_local_models(asr_dir, speaker_model_path, vad_model_path)
            asr_path = Path(asr_dir)
            if not status.asr_ready:
                archive_dest = asr_path.parent / SENSEVOICE_INT8_ARCHIVE
                _download_with_mirrors(asr_urls, archive_dest)
                _safe_extract_tar_bz2(archive_dest, asr_path.parent)
                archive_dest.unlink(missing_ok=True)

            spk_path = Path(speaker_model_path)
            if not status.speaker_ready:
                _download_with_mirrors(speaker_urls, spk_path)

            vad_path = Path(vad_model_path)
            if not status.vad_ready:
                _download_with_mirrors(vad_urls, vad_path)

            return inspect_local_models(asr_dir, speaker_model_path, vad_model_path)
        except Exception as exc:
            self.last_error = str(exc)
            raise
        finally:
            with self._lock:
                self.downloading = False
