"""Local ONNX model discovery, validation, and safe archive downloader."""

from __future__ import annotations

from dataclasses import dataclass
import logging
from pathlib import Path
import tarfile
import threading
from typing import Any
import httpx

from src.shared.download_progress import DownloadProgressTracker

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


def _safe_extract_tar_bz2(
    archive_path: Path,
    target_parent: Path,
    tracker: DownloadProgressTracker | None = None,
) -> None:
    """Extract tar.bz2 safely while blocking path traversal entries."""
    resolved_root = target_parent.resolve()
    if tracker is not None:
        tracker.set_phase(
            "extracting",
            stage_message="正在解压 SenseVoice 离线语音识别模型...",
            percent=100.0,
        )
    with tarfile.open(archive_path, "r:bz2") as tf:
        for member in tf.getmembers():
            member_dest = (target_parent / member.name).resolve()
            if not str(member_dest).startswith(str(resolved_root)):
                raise ValueError(f"Unsafe archive member path blocked: {member.name}")
        tf.extractall(target_parent)


def _parse_content_length(headers: httpx.Headers) -> int | None:
    """Parse HTTP Content-Length header into a positive integer when available."""
    raw = headers.get("content-length")
    if not raw:
        return None
    try:
        value = int(raw.strip())
    except ValueError:
        return None
    return value if value > 0 else None


def _download_with_mirrors(
    urls: tuple[str, ...],
    dest_path: Path,
    timeout: float = 300.0,
    tracker: DownloadProgressTracker | None = None,
    stage_message: str | None = None,
) -> Path:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    part_path = dest_path.with_suffix(dest_path.suffix + ".part")
    last_exc: Exception | None = None

    for idx, url in enumerate(urls):
        try:
            logger.info("Downloading ONNX asset from %s -> %s", url, dest_path)
            if tracker is not None and idx > 0:
                retry_msg = f"{stage_message}（切换备用镜像 {idx + 1}/{len(urls)}）" if stage_message else None
                tracker.reset_current_item(stage_message=retry_msg)
            with httpx.Client(timeout=timeout, follow_redirects=True) as client:
                with client.stream("GET", url) as resp:
                    resp.raise_for_status()
                    if tracker is not None:
                        tracker.set_item_total(_parse_content_length(resp.headers))
                    with part_path.open("wb") as fh:
                        for chunk in resp.iter_bytes(chunk_size=1024 * 64):
                            if chunk:
                                fh.write(chunk)
                                if tracker is not None:
                                    tracker.advance_bytes(len(chunk))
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
        self.progress_tracker = DownloadProgressTracker()

    def get_progress(self) -> dict[str, Any]:
        """Return a thread-safe snapshot of current ONNX model download progress."""
        return self.progress_tracker.snapshot()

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
            missing_steps: list[str] = []
            if not status.asr_ready:
                missing_steps.append("asr")
            if not status.speaker_ready:
                missing_steps.append("speaker")
            if not status.vad_ready:
                missing_steps.append("vad")

            total_items = len(missing_steps)
            if total_items == 0:
                self.progress_tracker.start(0, "离线 ONNX 模型已全部就绪。")
                self.progress_tracker.finish("离线 ONNX 模型已全部就绪。")
                return status

            self.progress_tracker.start(
                total_items,
                f"准备下载 {total_items} 个离线 ONNX 模型...",
            )
            step_index = 0

            asr_path = Path(asr_dir)
            if not status.asr_ready:
                step_index += 1
                item_label = "SenseVoice 离线语音识别模型"
                msg = f"正在下载 [{step_index}/{total_items}] {item_label}"
                self.progress_tracker.begin_item(item_label, stage_message=msg)
                archive_dest = asr_path.parent / SENSEVOICE_INT8_ARCHIVE
                _download_with_mirrors(
                    asr_urls,
                    archive_dest,
                    tracker=self.progress_tracker,
                    stage_message=msg,
                )
                _safe_extract_tar_bz2(
                    archive_dest,
                    asr_path.parent,
                    tracker=self.progress_tracker,
                )
                archive_dest.unlink(missing_ok=True)
                self.progress_tracker.complete_item(
                    f"已完成 [{step_index}/{total_items}] {item_label}"
                )

            spk_path = Path(speaker_model_path)
            if not status.speaker_ready:
                step_index += 1
                item_label = "ERes2NetV2 本地声纹识别模型"
                msg = f"正在下载 [{step_index}/{total_items}] {item_label}"
                self.progress_tracker.begin_item(item_label, stage_message=msg)
                _download_with_mirrors(
                    speaker_urls,
                    spk_path,
                    tracker=self.progress_tracker,
                    stage_message=msg,
                )
                self.progress_tracker.complete_item(
                    f"已完成 [{step_index}/{total_items}] {item_label}"
                )

            vad_path = Path(vad_model_path)
            if not status.vad_ready:
                step_index += 1
                item_label = "Silero VAD 人声检测模型"
                msg = f"正在下载 [{step_index}/{total_items}] {item_label}"
                self.progress_tracker.begin_item(item_label, stage_message=msg)
                _download_with_mirrors(
                    vad_urls,
                    vad_path,
                    tracker=self.progress_tracker,
                    stage_message=msg,
                )
                self.progress_tracker.complete_item(
                    f"已完成 [{step_index}/{total_items}] {item_label}"
                )

            self.progress_tracker.finish("离线 ONNX 模型已全部下载并准备就绪。")
            return inspect_local_models(asr_dir, speaker_model_path, vad_model_path)
        except Exception as exc:
            self.last_error = str(exc)
            self.progress_tracker.fail(f"下载失败：{exc}")
            raise
        finally:
            with self._lock:
                self.downloading = False
