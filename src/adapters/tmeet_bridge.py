"""Optional bridge to Tencent Meeting `tmeet` CLI for auth checks and active meeting hints."""

from __future__ import annotations

import json
import logging
import shutil
import subprocess
from typing import Any, Optional

logger = logging.getLogger(__name__)


class TmeetBridge:
    """Read-only helper around local `tmeet` CLI if installed and authenticated."""

    def __init__(self, executable: str = "tmeet") -> None:
        self._executable = executable

    def is_available(self) -> bool:
        return shutil.which(self._executable) is not None

    def get_auth_status(self) -> dict[str, Any]:
        """Inspect current tmeet login state without triggering login flows."""
        if not self.is_available():
            return {"installed": False, "logged_in": False}
        data = self._run_json(["auth", "status"])
        return {
            "installed": True,
            "logged_in": bool(data),
            "raw": data,
        }

    def list_active_meetings(self) -> list[dict[str, Any]]:
        """Query currently active or upcoming meetings via `tmeet meeting list`."""
        if not self.is_available():
            return []
        resp = self._run_json(["meeting", "list"])
        if not resp:
            return []
        data = resp.get("data") or {}
        meetings = data.get("meeting_info_list") or []
        return [
            {
                "meeting_code": m.get("meeting_code"),
                "subject": m.get("subject"),
                "status": m.get("status"),
            }
            for m in meetings
            if isinstance(m, dict)
        ]

    def _run_json(self, args: list[str], timeout: float = 8.0) -> Optional[dict[str, Any]]:
        try:
            proc = subprocess.run(
                [self._executable, *args],
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=timeout,
                check=False,
            )
            if proc.returncode != 0:
                logger.debug("tmeet %s exited with %d: %s", args, proc.returncode, proc.stderr.strip())
                return None
            return json.loads(proc.stdout.strip() or "{}")
        except Exception:
            logger.debug("Failed running tmeet %s", args, exc_info=True)
            return None
