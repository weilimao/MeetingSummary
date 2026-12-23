"""Per-turn MP3 audio clip encoding, atomic persistence, safe lookup, and cleanup."""

from __future__ import annotations

import logging
from pathlib import Path
import re
import shutil
import time
from typing import Optional
import uuid
import numpy as np

from src.shared.config import AudioBitratePreset, StorageConfig

logger = logging.getLogger(__name__)

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,80}$")

AUDIO_BITRATE_PRESETS: dict[AudioBitratePreset, dict[str, object]] = {
    "standard_32k": {
        "code": "standard_32k",
        "label": "标准清晰 32 kbps（约 13.8 MB/小时发言）",
        "bitrate_kbps": 32,
        "compression_level": 0.85,
    },
    "compact_24k": {
        "code": "compact_24k",
        "label": "省空间 24 kbps（约 10.4 MB/小时发言）",
        "bitrate_kbps": 24,
        "compression_level": 0.9,
    },
}


def list_audio_bitrate_presets() -> list[dict[str, object]]:
    """Return user-selectable MP3 bitrate preset metadata for UI rendering."""
    return [
        {
            "code": meta["code"],
            "label": meta["label"],
            "bitrate_kbps": meta["bitrate_kbps"],
        }
        for meta in AUDIO_BITRATE_PRESETS.values()
    ]


class TurnAudioStore:
    """Stores optional compressed MP3 clips per transcript turn under data/audio/{meeting_id}/."""

    def __init__(self, storage_config: StorageConfig) -> None:
        self._config = storage_config

    @property
    def audio_root(self) -> Path:
        return Path(self._config.audio_dir)

    @property
    def enabled(self) -> bool:
        return bool(self._config.enable_turn_audio)

    @property
    def bitrate_preset(self) -> AudioBitratePreset:
        preset = self._config.audio_bitrate_preset
        return preset if preset in AUDIO_BITRATE_PRESETS else "standard_32k"

    @staticmethod
    def _is_safe_id(value: str) -> bool:
        return bool(_SAFE_ID_RE.match(value or ""))

    def _encode_mp3(self, target_path: Path, samples: np.ndarray, sample_rate: int) -> None:
        import soundfile as sf

        preset_meta = AUDIO_BITRATE_PRESETS[self.bitrate_preset]
        compression_level = float(preset_meta["compression_level"])
        mono = np.clip(np.asarray(samples, dtype=np.float32).reshape(-1), -1.0, 1.0)
        sf.write(
            str(target_path),
            mono,
            int(sample_rate),
            format="MP3",
            subtype="MPEG_LAYER_III",
            bitrate_mode="CONSTANT",
            compression_level=compression_level,
        )

    def save_turn_audio(
        self,
        meeting_id: str,
        turn_id: str,
        samples: np.ndarray,
        sample_rate: int,
    ) -> str:
        """Encode and atomically persist a single utterance clip; returns relative POSIX path or ''."""
        if not self.enabled:
            return ""
        if samples is None or sample_rate <= 0:
            return ""
        arr = np.asarray(samples, dtype=np.float32).reshape(-1)
        if arr.size == 0:
            return ""
        if not self._is_safe_id(meeting_id) or not self._is_safe_id(turn_id):
            logger.warning("Refused to persist turn audio with unsafe IDs: %s / %s", meeting_id, turn_id)
            return ""

        meeting_dir = self.audio_root / meeting_id
        meeting_dir.mkdir(parents=True, exist_ok=True)
        final_path = meeting_dir / f"{turn_id}.mp3"
        tmp_path = meeting_dir / f".{turn_id}.{uuid.uuid4().hex[:6]}.tmp.mp3"
        try:
            self._encode_mp3(tmp_path, arr, sample_rate)
            tmp_path.replace(final_path)
            return f"{meeting_id}/{turn_id}.mp3"
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    def resolve_audio_file(self, rel_path: Optional[str]) -> Optional[Path]:
        """Safely resolve a stored relative audio path inside audio_root, blocking traversal."""
        cleaned = (rel_path or "").strip()
        if not cleaned:
            return None
        candidate_rel = Path(cleaned)
        if candidate_rel.is_absolute():
            return None
        root_resolved = self.audio_root.resolve()
        try:
            resolved = (root_resolved / candidate_rel).resolve()
        except OSError:
            return None
        if not resolved.is_relative_to(root_resolved) or not resolved.is_file():
            return None
        return resolved

    def delete_meeting_audio(self, meeting_id: str) -> int:
        """Delete all persisted turn audio clips for a single meeting and return removed file count."""
        if not self._is_safe_id(meeting_id):
            return 0
        root_resolved = self.audio_root.resolve()
        target_dir = (root_resolved / meeting_id).resolve()
        if not target_dir.is_relative_to(root_resolved) or target_dir == root_resolved:
            return 0
        if not target_dir.is_dir():
            return 0
        removed = sum(1 for item in target_dir.rglob("*") if item.is_file())
        shutil.rmtree(target_dir, ignore_errors=False)
        return removed

    def get_stats(self) -> dict[str, object]:
        """Return total disk footprint, clip count, and meeting folder count for turn audio."""
        root = self.audio_root
        file_count = 0
        total_bytes = 0
        meetings_with_audio: set[str] = set()
        if root.is_dir():
            for entry in root.rglob("*.mp3"):
                if not entry.is_file():
                    continue
                if entry.name.startswith("."):
                    continue
                try:
                    total_bytes += entry.stat().st_size
                except OSError:
                    continue
                file_count += 1
                try:
                    rel = entry.relative_to(root)
                    if len(rel.parts) >= 2:
                        meetings_with_audio.add(rel.parts[0])
                except ValueError:
                    pass
        return {
            "audio_dir": str(root),
            "file_count": file_count,
            "meeting_count": len(meetings_with_audio),
            "total_bytes": total_bytes,
        }

    def cleanup(
        self,
        *,
        older_than_days: Optional[int] = None,
        delete_all: bool = False,
        exclude_meeting_id: Optional[str] = None,
    ) -> dict[str, object]:
        """Delete all or expired audio clips, skipping an optional actively recording meeting."""
        root = self.audio_root
        if not root.is_dir():
            return {
                "deleted_files": 0,
                "freed_bytes": 0,
                "cleared_rel_paths": [],
                "skipped_active_meeting": False,
            }

        if not delete_all and (older_than_days is None or older_than_days <= 0):
            raise ValueError("请指定有效的保留天数（>= 1）或选择清空全部录音。")

        cutoff_ts = None if delete_all else (time.time() - older_than_days * 86400)
        deleted_files = 0
        freed_bytes = 0
        cleared_rel_paths: list[str] = []
        skipped_active = False

        for entry in list(root.rglob("*.mp3")):
            if not entry.is_file():
                continue
            try:
                rel = entry.relative_to(root)
            except ValueError:
                continue
            meeting_folder = rel.parts[0] if len(rel.parts) >= 2 else ""
            if exclude_meeting_id and meeting_folder == exclude_meeting_id:
                skipped_active = True
                continue
            if entry.name.startswith("."):
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            if cutoff_ts is not None and st.st_mtime >= cutoff_ts:
                continue
            try:
                entry.unlink()
            except OSError:
                logger.warning("Failed removing audio clip %s during cleanup", entry, exc_info=True)
                continue
            deleted_files += 1
            freed_bytes += st.st_size
            cleared_rel_paths.append(rel.as_posix())

        # Remove meeting folders that became empty after cleanup
        for child in list(root.iterdir()):
            if not child.is_dir():
                continue
            if exclude_meeting_id and child.name == exclude_meeting_id:
                continue
            try:
                if not any(child.iterdir()):
                    child.rmdir()
            except OSError:
                pass

        return {
            "deleted_files": deleted_files,
            "freed_bytes": freed_bytes,
            "cleared_rel_paths": cleared_rel_paths,
            "skipped_active_meeting": skipped_active,
        }
