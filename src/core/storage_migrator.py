"""Safe validation and migration of user config, SQLite DB, exports, and models."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
import logging
from pathlib import Path
import shutil
import uuid
import yaml

from src.shared.paths import to_portable_data_path

logger = logging.getLogger(__name__)

_WAL_SIDECAR_SUFFIXES = (".db-wal", ".db-shm", ".sqlite-wal", ".sqlite-shm")
_DISK_MARGIN_BYTES = 32 * 1024 * 1024  # 32 MiB safety headroom


@dataclass(slots=True)
class StorageMigrationResult:
    """Summary of a completed data directory switch/migration."""

    source_dir: str
    target_dir: str
    migrated_existing: bool
    copied_files: int
    copied_bytes: int


def validate_target_directory(
    source_dir: Path,
    target_dir: Path,
    *,
    migrate_existing: bool = True,
) -> Path:
    """Validate that target_dir is distinct, writable, and safe for migration."""
    src = source_dir.expanduser().resolve()
    dst = target_dir.expanduser().resolve()

    if src == dst:
        raise ValueError("新目录与当前存储目录相同，无需切换。")

    if migrate_existing and (dst.is_relative_to(src) or src.is_relative_to(dst)):
        raise ValueError("开启数据迁移时，新目录不能与当前目录存在父子包含关系，请选择独立的文件夹。")

    if dst.exists() and not dst.is_dir():
        raise ValueError(f"目标路径不是文件夹：{dst}")

    try:
        dst.mkdir(parents=True, exist_ok=True)
        probe = dst / f".txhy_write_probe_{uuid.uuid4().hex}.tmp"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink(missing_ok=True)
    except OSError as exc:
        raise ValueError(f"目标文件夹不可写：{exc}") from exc

    return dst


def _is_wal_sidecar(path: Path) -> bool:
    name = path.name.lower()
    return any(name.endswith(suffix) for suffix in _WAL_SIDECAR_SUFFIXES)


def _collect_payload_files(source_dir: Path) -> list[tuple[Path, Path]]:
    """Collect (src_file, relative_path) pairs for config.yaml, data/, and models/."""
    items: list[tuple[Path, Path]] = []
    cfg_file = source_dir / "config.yaml"
    if cfg_file.is_file():
        items.append((cfg_file, Path("config.yaml")))

    for folder_name in ("data", "models"):
        folder = source_dir / folder_name
        if not folder.is_dir():
            continue
        for entry in folder.rglob("*"):
            if not entry.is_file():
                continue
            if folder_name == "data" and _is_wal_sidecar(entry):
                continue
            rel = entry.relative_to(source_dir)
            items.append((entry, rel))
    return items


def _ensure_enough_disk_space(target_dir: Path, payload_items: list[tuple[Path, Path]]) -> None:
    required = 0
    for src_file, rel in payload_items:
        dst_file = target_dir / rel
        if dst_file.is_file():
            try:
                if dst_file.stat().st_size == src_file.stat().st_size and rel.parts[0] == "models":
                    continue
            except OSError:
                pass
        try:
            required += src_file.stat().st_size
        except OSError:
            pass

    if required <= 0:
        return
    free_bytes = shutil.disk_usage(target_dir).free
    if free_bytes < required + _DISK_MARGIN_BYTES:
        need_mb = round((required + _DISK_MARGIN_BYTES) / (1024 * 1024), 1)
        avail_mb = round(free_bytes / (1024 * 1024), 1)
        raise ValueError(f"目标磁盘剩余空间不足（约需 {need_mb} MB，当前可用 {avail_mb} MB）。")


def _backup_existing_file(path: Path, tag: str) -> None:
    if not path.is_file():
        return
    backup = path.with_name(f"{path.name}.bak-{tag}")
    shutil.copy2(path, backup)


def _rewrite_migrated_config(src_cfg: Path, dst_cfg: Path, source_dir: Path, tag: str) -> int:
    """Copy config.yaml to dst_cfg while normalizing paths under source_dir back to relative."""
    _backup_existing_file(dst_cfg, tag)
    raw_text = src_cfg.read_text(encoding="utf-8")
    loaded = yaml.safe_load(raw_text)
    if not isinstance(loaded, dict):
        dst_cfg.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_cfg, dst_cfg)
        return src_cfg.stat().st_size

    storage = loaded.get("storage")
    if isinstance(storage, dict):
        for key in ("db_path", "export_dir", "audio_dir"):
            if storage.get(key):
                storage[key] = to_portable_data_path(storage[key], source_dir)
    asr = loaded.get("asr")
    if isinstance(asr, dict):
        for key in ("sherpa_model_dir", "silero_vad_model"):
            if asr.get(key):
                asr[key] = to_portable_data_path(asr[key], source_dir)
    speaker = loaded.get("speaker")
    if isinstance(speaker, dict) and speaker.get("sherpa_speaker_model"):
        speaker["sherpa_speaker_model"] = to_portable_data_path(
            speaker["sherpa_speaker_model"], source_dir
        )

    dst_cfg.parent.mkdir(parents=True, exist_ok=True)
    tmp_cfg = dst_cfg.with_suffix(".yaml.tmp")
    tmp_cfg.write_text(
        yaml.safe_dump(loaded, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    tmp_cfg.replace(dst_cfg)
    return dst_cfg.stat().st_size


def migrate_data_directory(
    source_dir: Path,
    target_dir: Path,
    *,
    migrate_existing: bool = True,
) -> StorageMigrationResult:
    """Validate target_dir and optionally copy config, SQLite DB, exports, and models."""
    src = source_dir.expanduser().resolve()
    dst = validate_target_directory(src, target_dir, migrate_existing=migrate_existing)

    if not migrate_existing:
        return StorageMigrationResult(
            source_dir=str(src),
            target_dir=str(dst),
            migrated_existing=False,
            copied_files=0,
            copied_bytes=0,
        )

    payload_items = _collect_payload_files(src)
    _ensure_enough_disk_space(dst, payload_items)

    tag = datetime.now().strftime("%Y%m%d%H%M%S")
    copied_files = 0
    copied_bytes = 0

    for src_file, rel in payload_items:
        dst_file = dst / rel
        if rel == Path("config.yaml"):
            copied_bytes += _rewrite_migrated_config(src_file, dst_file, src, tag)
            copied_files += 1
            continue

        if rel.parts[0] == "models" and dst_file.is_file():
            try:
                if dst_file.stat().st_size == src_file.stat().st_size:
                    continue
            except OSError:
                pass

        if rel.parts[0] == "data" and dst_file.suffix.lower() in (".db", ".sqlite"):
            for suffix in ("-wal", "-shm"):
                stale = dst_file.with_name(f"{dst_file.name}{suffix}")
                if stale.exists():
                    stale.unlink(missing_ok=True)
            _backup_existing_file(dst_file, tag)

        dst_file.parent.mkdir(parents=True, exist_ok=True)
        tmp_dst = dst_file.with_name(f".{dst_file.name}.{uuid.uuid4().hex[:8]}.part")
        try:
            shutil.copy2(src_file, tmp_dst)
            tmp_dst.replace(dst_file)
        except Exception:
            tmp_dst.unlink(missing_ok=True)
            raise

        copied_files += 1
        copied_bytes += src_file.stat().st_size

    logger.info(
        "Migrated %d files (%d bytes) from %s -> %s",
        copied_files,
        copied_bytes,
        src,
        dst,
    )
    return StorageMigrationResult(
        source_dir=str(src),
        target_dir=str(dst),
        migrated_existing=True,
        copied_files=copied_files,
        copied_bytes=copied_bytes,
    )
