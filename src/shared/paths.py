"""Runtime path resolution separating read-only bundle assets from writable user data."""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import sys
from typing import Optional

APP_DATA_DIR_NAME = "TXHYMeetingSummary"
DATA_LOCATION_FILENAME = "data_location.json"
ENV_DATA_DIR = "TXHY_DATA_DIR"
ENV_BOOTSTRAP_DIR = "TXHY_BOOTSTRAP_DIR"
ENV_CONFIG_PATH = "TXHY_CONFIG_PATH"


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller/frozen executable."""
    return bool(getattr(sys, "frozen", False))


def get_source_root() -> Path:
    """Return the repository root when running from Python source."""
    return Path(__file__).resolve().parents[2]


def get_bundle_root() -> Path:
    """Return the read-only root containing bundled static assets and example configs."""
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return get_source_root()


def get_default_data_root() -> Path:
    """Return the default writable data root when no override or custom folder is configured."""
    bootstrap_override = os.getenv(ENV_BOOTSTRAP_DIR, "").strip()
    if bootstrap_override:
        return Path(bootstrap_override).expanduser().resolve()
    if is_frozen():
        if sys.platform == "darwin":
            return Path.home() / "Library" / "Application Support" / APP_DATA_DIR_NAME
        if sys.platform == "win32":
            appdata = os.environ.get("APPDATA", "").strip()
            base = Path(appdata) if appdata else (Path.home() / "AppData" / "Roaming")
            return base / APP_DATA_DIR_NAME
        xdg_config = os.environ.get("XDG_CONFIG_HOME", "").strip()
        base = Path(xdg_config) if xdg_config else (Path.home() / ".config")
        return base / APP_DATA_DIR_NAME
    return get_source_root()


def get_bootstrap_root() -> Path:
    """Return the fixed directory holding the data_location.json pointer file."""
    return get_default_data_root()


def get_data_location_file() -> Path:
    """Return the JSON pointer path storing user-selected custom data directory."""
    return get_bootstrap_root() / DATA_LOCATION_FILENAME


def load_custom_data_dir() -> Optional[Path]:
    """Read custom data directory from data_location.json unless TXHY_DATA_DIR overrides it."""
    if os.getenv(ENV_DATA_DIR, "").strip():
        return None
    loc_file = get_data_location_file()
    if not loc_file.is_file():
        return None
    try:
        payload = json.loads(loc_file.read_text(encoding="utf-8"))
        if isinstance(payload, dict):
            raw_dir = str(payload.get("data_dir") or "").strip()
            if raw_dir:
                return Path(raw_dir).expanduser().resolve()
    except Exception:
        return None
    return None


def save_custom_data_dir(target_dir: Optional[str | Path]) -> Optional[Path]:
    """Persist custom data directory pointer, or clear it when reverting to default."""
    loc_file = get_data_location_file()
    default_root = get_default_data_root().resolve()

    if target_dir is None or not str(target_dir).strip():
        if loc_file.exists():
            loc_file.unlink(missing_ok=True)
        return None

    resolved = Path(target_dir).expanduser().resolve()
    if resolved == default_root:
        if loc_file.exists():
            loc_file.unlink(missing_ok=True)
        return None

    loc_file.parent.mkdir(parents=True, exist_ok=True)
    tmp_file = loc_file.with_suffix(".json.tmp")
    tmp_file.write_text(
        json.dumps({"data_dir": str(resolved)}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    tmp_file.replace(loc_file)
    return resolved


def is_isolated_data_mode() -> bool:
    """Return True when runtime writes must resolve against an explicit/isolated data root."""
    return (
        is_frozen()
        or bool(os.getenv(ENV_DATA_DIR, "").strip())
        or bool(os.getenv(ENV_BOOTSTRAP_DIR, "").strip())
        or (load_custom_data_dir() is not None)
    )


def get_data_root() -> Path:
    """Return the active writable root for config, SQLite DB, exports, logs, and models."""
    override = os.getenv(ENV_DATA_DIR, "").strip()
    if override:
        return Path(override).expanduser().resolve()
    custom = load_custom_data_dir()
    if custom is not None:
        return custom
    return get_default_data_root()


def resolve_data_path(raw_path: str | Path, data_root: Optional[Path] = None) -> Path:
    """Resolve a potentially relative path against the writable data root."""
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    root = data_root if data_root is not None else get_data_root()
    return root / candidate


def to_portable_data_path(raw_path: str | Path, data_root: Optional[Path] = None) -> str:
    """Convert a path under data_root back to a portable POSIX relative path for config.yaml."""
    candidate = Path(raw_path)
    if not candidate.is_absolute():
        return candidate.as_posix()
    root = (data_root if data_root is not None else get_data_root()).resolve()
    try:
        rel = candidate.resolve().relative_to(root)
        return rel.as_posix()
    except ValueError:
        return str(candidate)


def resolve_config_path(
    config_path: Optional[str | Path] = None,
    data_root: Optional[Path] = None,
) -> Path:
    """Resolve the active config.yaml path while preserving dev-mode cwd behavior."""
    if config_path is not None:
        return Path(config_path)
    env_cfg = os.getenv(ENV_CONFIG_PATH, "").strip()
    if env_cfg:
        return Path(env_cfg)
    if is_isolated_data_mode():
        root = data_root if data_root is not None else get_data_root()
        return root / "config.yaml"
    return Path("config.yaml")


def ensure_user_config_file(
    resolved_config_path: Path,
    bundle_root: Optional[Path] = None,
) -> Path:
    """Initialize a clean user config from config.example.yaml on first isolated run."""
    if not is_isolated_data_mode() or resolved_config_path.exists():
        return resolved_config_path

    resolved_config_path.parent.mkdir(parents=True, exist_ok=True)
    template = (bundle_root or get_bundle_root()) / "config.example.yaml"
    if template.is_file():
        shutil.copyfile(template, resolved_config_path)
    return resolved_config_path
