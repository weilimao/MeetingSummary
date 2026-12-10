"""Thread-safe download progress tracker with smoothed speed and ETA estimation."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import threading
import time
from typing import Any, Callable


@dataclass(slots=True)
class DownloadProgressSnapshot:
    """Serializable snapshot of an ongoing or recently completed download task."""

    active: bool = False
    phase: str = "idle"
    stage_message: str = ""
    current_file: str = ""
    completed_items: int = 0
    total_items: int = 0
    downloaded_bytes: int = 0
    total_bytes: int | None = None
    percent: float | None = None
    speed_bps: float = 0.0
    eta_seconds: float | None = None


class DownloadProgressTracker:
    """Thread-safe progress tracker for HTTP streaming and cache-monitored downloads."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._lock = threading.Lock()
        self._clock = clock
        self._state = DownloadProgressSnapshot()
        self._item_start_time = 0.0
        self._last_sample_time = 0.0
        self._last_sample_bytes = 0

    def start(self, total_items: int, stage_message: str = "正在准备下载...") -> None:
        """Initialize a new download session."""
        now = self._clock()
        with self._lock:
            self._state = DownloadProgressSnapshot(
                active=True,
                phase="preparing",
                stage_message=stage_message,
                current_file="",
                completed_items=0,
                total_items=max(0, total_items),
                downloaded_bytes=0,
                total_bytes=None,
                percent=0.0 if total_items > 0 else None,
                speed_bps=0.0,
                eta_seconds=None,
            )
            self._item_start_time = now
            self._last_sample_time = now
            self._last_sample_bytes = 0

    def begin_item(
        self,
        item_name: str,
        total_bytes: int | None = None,
        stage_message: str | None = None,
    ) -> None:
        """Start tracking a new file or model stage."""
        now = self._clock()
        normalized_total = total_bytes if (total_bytes is not None and total_bytes > 0) else None
        with self._lock:
            self._state.active = True
            self._state.phase = "downloading"
            self._state.current_file = item_name
            if stage_message is not None:
                self._state.stage_message = stage_message
            self._state.downloaded_bytes = 0
            self._state.total_bytes = normalized_total
            self._state.percent = 0.0 if normalized_total is not None else None
            self._state.speed_bps = 0.0
            self._state.eta_seconds = None
            self._item_start_time = now
            self._last_sample_time = now
            self._last_sample_bytes = 0

    def set_item_total(self, total_bytes: int | None) -> None:
        """Update expected byte count for the active item (e.g. from HTTP Content-Length)."""
        normalized_total = total_bytes if (total_bytes is not None and total_bytes > 0) else None
        with self._lock:
            self._state.total_bytes = normalized_total
            if normalized_total is not None:
                self._state.percent = round(
                    min(100.0, (self._state.downloaded_bytes / normalized_total) * 100.0),
                    1,
                )
            else:
                self._state.percent = None
            self._recompute_eta_locked()

    def reset_current_item(
        self,
        total_bytes: int | None = None,
        stage_message: str | None = None,
    ) -> None:
        """Reset byte counters for the current item when retrying with a fallback mirror."""
        now = self._clock()
        normalized_total = total_bytes if (total_bytes is not None and total_bytes > 0) else None
        with self._lock:
            self._state.phase = "downloading"
            if stage_message is not None:
                self._state.stage_message = stage_message
            self._state.downloaded_bytes = 0
            self._state.total_bytes = normalized_total
            self._state.percent = 0.0 if normalized_total is not None else None
            self._state.speed_bps = 0.0
            self._state.eta_seconds = None
            self._item_start_time = now
            self._last_sample_time = now
            self._last_sample_bytes = 0

    def advance_bytes(self, delta: int) -> None:
        """Add downloaded chunk bytes for the active item and refresh speed/percent/ETA."""
        if delta <= 0:
            return
        now = self._clock()
        with self._lock:
            self._state.downloaded_bytes += delta
            if self._state.total_bytes and self._state.total_bytes > 0:
                self._state.percent = round(
                    min(100.0, (self._state.downloaded_bytes / self._state.total_bytes) * 100.0),
                    1,
                )
            self._update_speed_locked(now)
            self._recompute_eta_locked()

    def set_absolute_bytes(
        self,
        downloaded_bytes: int,
        total_bytes: int | None = None,
    ) -> None:
        """Set observed byte count directly (used by filesystem cache polling)."""
        now = self._clock()
        clamped = max(0, downloaded_bytes)
        with self._lock:
            self._state.downloaded_bytes = clamped
            if total_bytes is not None:
                self._state.total_bytes = total_bytes if total_bytes > 0 else None
            if self._state.total_bytes and self._state.total_bytes > 0:
                self._state.percent = round(
                    min(100.0, (clamped / self._state.total_bytes) * 100.0),
                    1,
                )
            if clamped < self._last_sample_bytes:
                self._last_sample_bytes = clamped
                self._last_sample_time = now
            else:
                self._update_speed_locked(now, decay_on_idle=True)
            self._recompute_eta_locked()

    def set_phase(
        self,
        phase: str,
        stage_message: str | None = None,
        current_file: str | None = None,
        percent: float | None = None,
    ) -> None:
        """Transition download phase (e.g. extracting or verifying)."""
        with self._lock:
            self._state.phase = phase
            if stage_message is not None:
                self._state.stage_message = stage_message
            if current_file is not None:
                self._state.current_file = current_file
            if percent is not None:
                self._state.percent = round(max(0.0, min(100.0, percent)), 1)
            if phase in ("extracting", "verifying"):
                self._state.speed_bps = 0.0
                self._state.eta_seconds = None

    def set_stage_message(self, stage_message: str) -> None:
        """Update only the human-readable stage message."""
        with self._lock:
            self._state.stage_message = stage_message

    def complete_item(self, stage_message: str | None = None) -> None:
        """Mark the current item as finished and advance completed item count."""
        with self._lock:
            if self._state.total_items > 0:
                self._state.completed_items = min(
                    self._state.total_items,
                    self._state.completed_items + 1,
                )
            else:
                self._state.completed_items += 1
            if self._state.total_bytes and self._state.total_bytes > 0:
                self._state.downloaded_bytes = max(
                    self._state.downloaded_bytes,
                    self._state.total_bytes,
                )
                self._state.percent = 100.0
            self._state.eta_seconds = 0.0 if self._state.total_bytes else None
            if stage_message is not None:
                self._state.stage_message = stage_message

    def finish(self, stage_message: str = "模型下载并准备就绪。") -> None:
        """Mark the whole download session as completed."""
        with self._lock:
            self._state.active = False
            self._state.phase = "completed"
            self._state.stage_message = stage_message
            if self._state.total_items > 0:
                self._state.completed_items = self._state.total_items
            self._state.percent = 100.0
            self._state.speed_bps = 0.0
            self._state.eta_seconds = 0.0

    def fail(self, error_message: str) -> None:
        """Mark the download session as failed."""
        with self._lock:
            self._state.active = False
            self._state.phase = "failed"
            self._state.stage_message = error_message
            self._state.speed_bps = 0.0
            self._state.eta_seconds = None

    def snapshot(self) -> dict[str, Any]:
        """Return a JSON-serializable copy of the current progress state."""
        with self._lock:
            return asdict(self._state)

    def _update_speed_locked(self, now: float, *, decay_on_idle: bool = False) -> None:
        dt = now - self._last_sample_time
        db = self._state.downloaded_bytes - self._last_sample_bytes
        if dt >= 0.25:
            if db > 0:
                inst = db / dt
                if self._state.speed_bps <= 0.0:
                    self._state.speed_bps = round(inst, 1)
                else:
                    self._state.speed_bps = round(0.35 * inst + 0.65 * self._state.speed_bps, 1)
                self._last_sample_time = now
                self._last_sample_bytes = self._state.downloaded_bytes
            elif decay_on_idle and dt >= 1.5:
                self._state.speed_bps = 0.0
                self._last_sample_time = now
                self._last_sample_bytes = self._state.downloaded_bytes
        elif self._state.speed_bps <= 0.0 and db > 0:
            elapsed = max(0.05, now - self._item_start_time)
            self._state.speed_bps = round(self._state.downloaded_bytes / elapsed, 1)

    def _recompute_eta_locked(self) -> None:
        total = self._state.total_bytes
        done = self._state.downloaded_bytes
        speed = self._state.speed_bps
        if total is None or total <= 0:
            self._state.eta_seconds = None
            return
        if done >= total:
            self._state.eta_seconds = 0.0
            return
        if speed > 0.0:
            self._state.eta_seconds = round((total - done) / speed, 1)
        else:
            self._state.eta_seconds = None
