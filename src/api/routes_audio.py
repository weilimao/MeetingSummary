"""REST endpoints for per-turn audio playback, recording toggle, stats, and cleanup."""

from __future__ import annotations

from typing import Optional
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from src.api.container import AppContainer
from src.core.turn_audio_store import list_audio_bitrate_presets
from src.shared.config import AudioBitratePreset
from src.shared.models import MeetingStatus


class UpdateTurnAudioSettingsRequest(BaseModel):
    enable_turn_audio: Optional[bool] = None
    audio_bitrate_preset: Optional[AudioBitratePreset] = None
    audio_retention_days: Optional[int] = Field(default=None, ge=0, le=3650)


class CleanupTurnAudioRequest(BaseModel):
    older_than_days: Optional[int] = Field(default=None, ge=1, le=3650)
    delete_all: bool = False


def _get_container(request: Request) -> AppContainer:
    return request.app.state.container


def _build_storage_payload(c: AppContainer) -> dict:
    store = c.turn_audio_store
    stats = (
        store.get_stats()
        if store is not None
        else {
            "audio_dir": str(c.config.storage.audio_dir),
            "file_count": 0,
            "meeting_count": 0,
            "total_bytes": 0,
        }
    )
    return {
        "enable_turn_audio": bool(c.config.storage.enable_turn_audio),
        "audio_bitrate_preset": c.config.storage.audio_bitrate_preset,
        "audio_retention_days": int(c.config.storage.audio_retention_days),
        "presets": list_audio_bitrate_presets(),
        "stats": stats,
    }


def create_audio_router() -> APIRouter:
    router = APIRouter(tags=["turn-audio"])

    @router.get("/api/meetings/{meeting_id}/turns/{turn_id}/audio")
    async def get_turn_audio(meeting_id: str, turn_id: str, request: Request) -> FileResponse:
        c = _get_container(request)
        store = c.turn_audio_store
        if store is None:
            raise HTTPException(status_code=404, detail="当前未启用逐字稿录音存储组件。")
        getter = getattr(c.repo, "get_turn_audio_path", None)
        if not callable(getter):
            raise HTTPException(status_code=404, detail="当前存储层不支持读取发言录音。")
        rel_path = getter(meeting_id, turn_id)
        if rel_path is None:
            raise HTTPException(status_code=404, detail="未找到对应的发言记录。")
        resolved = store.resolve_audio_file(rel_path)
        if resolved is None:
            raise HTTPException(status_code=404, detail="该条发言暂无本地录音文件或已被清理。")
        return FileResponse(
            path=str(resolved),
            media_type="audio/mpeg",
            headers={
                "Accept-Ranges": "bytes",
                "Cache-Control": "private, max-age=3600",
            },
        )

    @router.get("/api/storage/audio")
    async def get_turn_audio_storage(request: Request) -> dict:
        c = _get_container(request)
        return _build_storage_payload(c)

    @router.put("/api/storage/audio")
    async def update_turn_audio_storage(
        body: UpdateTurnAudioSettingsRequest,
        request: Request,
    ) -> dict:
        c = _get_container(request)
        if body.enable_turn_audio is not None:
            c.config.storage.enable_turn_audio = bool(body.enable_turn_audio)
        if body.audio_bitrate_preset is not None:
            c.config.storage.audio_bitrate_preset = body.audio_bitrate_preset
        if body.audio_retention_days is not None:
            c.config.storage.audio_retention_days = int(body.audio_retention_days)
        c.persist_config()
        payload = _build_storage_payload(c)
        payload["ok"] = True
        return payload

    @router.post("/api/storage/audio/cleanup")
    async def cleanup_turn_audio_storage(
        body: CleanupTurnAudioRequest,
        request: Request,
    ) -> dict:
        c = _get_container(request)
        store = c.turn_audio_store
        if store is None:
            return {
                "ok": True,
                "deleted_files": 0,
                "freed_bytes": 0,
                "skipped_active_meeting": False,
                "stats": _build_storage_payload(c)["stats"],
            }
        active = c.pipeline.active_session
        active_id = (
            active.meeting_id
            if active is not None and active.status in (MeetingStatus.RUNNING, MeetingStatus.STOPPING)
            else None
        )
        try:
            result = store.cleanup(
                older_than_days=body.older_than_days,
                delete_all=body.delete_all,
                exclude_meeting_id=active_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if body.delete_all:
            clear_all = getattr(c.repo, "clear_all_turn_audio_paths", None)
            if callable(clear_all):
                clear_all(exclude_meeting_id=active_id)
        else:
            clear_paths = getattr(c.repo, "clear_turn_audio_by_rel_paths", None)
            if callable(clear_paths):
                clear_paths(list(result.get("cleared_rel_paths", [])))

        return {
            "ok": True,
            "deleted_files": int(result["deleted_files"]),
            "freed_bytes": int(result["freed_bytes"]),
            "skipped_active_meeting": bool(result["skipped_active_meeting"]),
            "stats": store.get_stats(),
        }

    return router
