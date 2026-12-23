"""REST endpoints for meeting lifecycle, role attribution, summarization, and Q&A."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
from datetime import datetime, timezone
import json
import logging
from typing import Literal, Optional
from urllib.parse import quote
from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import PlainTextResponse, StreamingResponse
from pydantic import BaseModel, Field

from src.api.container import AppContainer
from src.api.qa_schemas import QaHistoryTurn
from src.core.meeting_exporter import (
    build_export_filename,
    build_meeting_markdown,
    delete_meeting_archive,
    save_meeting_archive,
    split_latest_summaries,
)
from src.core.meeting_naming import is_default_meeting_title
from src.shared.models import MeetingSession, MeetingStatus

logger = logging.getLogger(__name__)
AUTO_NAMING_TIMEOUT_SECONDS = 45.0


class StartMeetingRequest(BaseModel):
    title: str = Field(default="", max_length=120)
    external_meeting_code: Optional[str] = Field(default=None, max_length=32)


class StopMeetingRequest(BaseModel):
    title: Optional[str] = Field(default=None, max_length=120)
    meeting_id: Optional[str] = Field(default=None, max_length=64)


class UpdateTitleRequest(BaseModel):
    title: str = Field(min_length=1, max_length=120)


class RenameSpeakerRequest(BaseModel):
    speaker_id: str = Field(min_length=1, max_length=64)
    display_name: str = Field(min_length=1, max_length=64)
    role: str = Field(default="", max_length=64)
    persist_voiceprint: bool = False


class SummarizeRequest(BaseModel):
    incremental: bool = False
    detail_level: Optional[str] = Field(default=None, max_length=32)


class AskQuestionRequest(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    source_kind: Literal["turns", "final", "incremental"] = "turns"
    history: list[QaHistoryTurn] = Field(default_factory=list, max_length=40)


def _get_container(request: Request) -> AppContainer:
    return request.app.state.container


def _sync_archive_if_needed(c: AppContainer, meeting: MeetingSession) -> Optional[str]:
    """Write or refresh Markdown archive on disk when a meeting has turns or summaries."""
    turns = c.repo.list_turns(meeting.meeting_id)
    summaries = c.repo.list_summaries(meeting.meeting_id)
    if not turns and not summaries:
        return None
    archive_path = save_meeting_archive(
        c.config.storage.export_dir,
        meeting,
        turns,
        summaries,
    )
    return str(archive_path)


def _reconcile_if_orphaned(c: AppContainer, meeting: MeetingSession) -> bool:
    """Return whether meeting is actively running in-process; heal stale DB running rows."""
    active = c.pipeline.active_session
    is_live = bool(
        active is not None
        and active.meeting_id == meeting.meeting_id
        and active.status in (MeetingStatus.RUNNING, MeetingStatus.STOPPING)
    )
    if not is_live and meeting.status in (MeetingStatus.RUNNING, MeetingStatus.STOPPING):
        ended_at = meeting.ended_at or datetime.now(timezone.utc).isoformat()
        c.repo.update_meeting_status(meeting.meeting_id, MeetingStatus.ENDED.value, ended_at)
        meeting.status = MeetingStatus.ENDED
        meeting.ended_at = ended_at
        _sync_archive_if_needed(c, meeting)
    return is_live


async def _auto_name_meeting_after_stop(
    c: AppContainer,
    meeting_id: str,
    original_title: str,
) -> None:
    """Summarize ended meeting content to generate a descriptive title without blocking /stop."""
    status = "failed"
    reason = ""
    try:
        generated = await asyncio.wait_for(
            c.summarizer.generate_meeting_title(meeting_id),
            timeout=AUTO_NAMING_TIMEOUT_SECONDS,
        )
        if not generated:
            status = "skipped"
            reason = "empty_title"
            return
        current = c.repo.get_meeting(meeting_id)
        if current is None:
            status = "skipped"
            reason = "meeting_not_found"
            return
        # Guard against overwriting a user-customized rename submitted while AI naming was running.
        if current.title != original_title and not is_default_meeting_title(current.title):
            status = "skipped"
            reason = "custom_title_preserved"
            return
        if not c.repo.update_meeting_title(meeting_id, generated):
            status = "skipped"
            reason = "update_rejected"
            return
        updated = c.repo.get_meeting(meeting_id)
        if updated is not None and updated.status == MeetingStatus.ENDED:
            _sync_archive_if_needed(c, updated)
        status = "updated"
        await c.event_bus.publish(
            "meeting.title_updated",
            {
                "meeting_id": meeting_id,
                "title": generated,
                "source": "ai_auto",
            },
        )
    except asyncio.TimeoutError:
        status = "failed"
        reason = "timeout"
        logger.warning("Auto-naming timed out for meeting=%s", meeting_id)
    except Exception:
        status = "failed"
        reason = "error"
        logger.warning("Auto-naming failed for meeting=%s", meeting_id, exc_info=True)
    finally:
        if status != "updated":
            try:
                await c.event_bus.publish(
                    "meeting.auto_naming_finished",
                    {
                        "meeting_id": meeting_id,
                        "status": status,
                        "reason": reason,
                    },
                )
            except Exception:
                logger.warning(
                    "Failed to publish auto-naming completion for meeting=%s",
                    meeting_id,
                    exc_info=True,
                )


def _should_schedule_auto_naming(
    c: AppContainer,
    session: MeetingSession,
    turns: list,
) -> bool:
    """Return True when ended meeting has default title, non-empty speech, and configured LLM key."""
    if not is_default_meeting_title(session.title):
        return False
    if not any(getattr(t, "text", "").strip() for t in turns):
        return False
    profile = c.config.get_active_llm_profile()
    return bool(profile.api_key.strip())


def create_meeting_router() -> APIRouter:
    router = APIRouter(prefix="/api/meetings", tags=["meetings"])

    @router.get("/active")
    async def get_active_meeting(request: Request) -> dict:
        c = _get_container(request)
        active = c.pipeline.active_session
        speakers = [
            {
                "speaker_id": s.speaker_id,
                "display_name": s.display_name,
                "role": s.role,
                "is_local_user": s.is_local_user,
                "is_registered": s.is_registered,
                "sample_count": s.sample_count,
            }
            for s in c.speaker_manager.list_session_speakers()
        ]
        return {
            "active": asdict(active) if active else None,
            "speakers": speakers,
            "audio_devices": getattr(c.audio_source, "active_devices", {}),
            "audio_channels": {
                "enable_mic": c.config.audio.enable_mic,
                "enable_loopback": c.config.audio.enable_loopback,
            },
        }

    @router.post("/start")
    async def start_meeting(body: StartMeetingRequest, request: Request) -> dict:
        c = _get_container(request)
        try:
            session = await c.pipeline.start_meeting(
                title=body.title,
                external_meeting_code=body.external_meeting_code,
            )
            return {
                "meeting": asdict(session),
                "audio_devices": getattr(c.audio_source, "active_devices", {}),
                "audio_channels": {
                    "enable_mic": c.config.audio.enable_mic,
                    "enable_loopback": c.config.audio.enable_loopback,
                },
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"启动监听失败: {exc}") from exc

    @router.post("/stop")
    async def stop_meeting(
        request: Request,
        body: Optional[StopMeetingRequest] = Body(default=None),
    ) -> dict:
        c = _get_container(request)
        active = c.pipeline.active_session
        if active is not None and body is not None and body.title is not None:
            cleaned_title = body.title.strip()
            if (
                cleaned_title
                and cleaned_title != active.title
                and not (
                    is_default_meeting_title(cleaned_title)
                    and not is_default_meeting_title(active.title)
                )
            ):
                active.title = cleaned_title
                c.repo.update_meeting_title(active.meeting_id, cleaned_title)

        session = await c.pipeline.stop_meeting()
        if session is None and body is not None and body.meeting_id:
            orphaned = c.repo.get_meeting(body.meeting_id)
            if orphaned is not None:
                if body.title is not None:
                    cleaned_title = body.title.strip()
                    if (
                        cleaned_title
                        and cleaned_title != orphaned.title
                        and not (
                            is_default_meeting_title(cleaned_title)
                            and not is_default_meeting_title(orphaned.title)
                        )
                    ):
                        orphaned.title = cleaned_title
                        c.repo.update_meeting_title(orphaned.meeting_id, cleaned_title)
                _reconcile_if_orphaned(c, orphaned)
                session = orphaned
        if session is None:
            raise HTTPException(status_code=404, detail="当前没有正在进行的会议监听。")

        turns = c.repo.list_turns(session.meeting_id)
        summaries = c.repo.list_summaries(session.meeting_id)
        archive_path = _sync_archive_if_needed(c, session)
        inc_count = sum(1 for s in summaries if s.is_incremental)
        final_count = sum(1 for s in summaries if not s.is_incremental)
        auto_naming_scheduled = False
        if _should_schedule_auto_naming(c, session, turns):
            auto_naming_scheduled = True
            c.spawn_background_task(
                _auto_name_meeting_after_stop(c, session.meeting_id, session.title)
            )
        return {
            "meeting": asdict(session),
            "saved": True,
            "turn_count": len(turns),
            "incremental_summary_count": inc_count,
            "final_summary_count": final_count,
            "archive_path": archive_path,
            "auto_naming_scheduled": auto_naming_scheduled,
        }

    @router.put("/{meeting_id}/title")
    async def update_meeting_title(
        meeting_id: str,
        body: UpdateTitleRequest,
        request: Request,
    ) -> dict:
        c = _get_container(request)
        cleaned = body.title.strip()
        if not cleaned:
            raise HTTPException(status_code=400, detail="会议主题不能为空")
        if not c.repo.update_meeting_title(meeting_id, cleaned):
            raise HTTPException(status_code=404, detail="会议记录不存在")
        active = c.pipeline.active_session
        if active is not None and active.meeting_id == meeting_id:
            active.title = cleaned
        meeting = c.repo.get_meeting(meeting_id)
        if meeting is not None and meeting.status == MeetingStatus.ENDED:
            _sync_archive_if_needed(c, meeting)
        await c.event_bus.publish(
            "meeting.title_updated",
            {
                "meeting_id": meeting_id,
                "title": cleaned,
                "source": "manual",
            },
        )
        return {"meeting": asdict(meeting)}

    @router.delete("/{meeting_id}")
    async def delete_meeting(meeting_id: str, request: Request) -> dict:
        c = _get_container(request)
        meeting = c.repo.get_meeting(meeting_id)
        if meeting is None:
            raise HTTPException(status_code=404, detail="会议记录不存在")
        active = c.pipeline.active_session
        is_live = bool(
            active is not None
            and active.meeting_id == meeting_id
            and active.status in (MeetingStatus.RUNNING, MeetingStatus.STOPPING)
        )
        if is_live:
            raise HTTPException(
                status_code=409,
                detail="当前会议正在监听中，请先停止监听后再删除。",
            )
        deleted = c.repo.delete_meeting(meeting_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="会议记录不存在")
        removed_archives = delete_meeting_archive(c.config.storage.export_dir, meeting_id)
        removed_audio_files = (
            c.turn_audio_store.delete_meeting_audio(meeting_id)
            if getattr(c, "turn_audio_store", None) is not None
            else 0
        )
        return {
            "ok": True,
            "meeting_id": meeting_id,
            "deleted_archives": removed_archives,
            "deleted_audio_files": removed_audio_files,
        }

    @router.get("")
    async def list_meetings(request: Request, limit: int = 30) -> dict:
        c = _get_container(request)
        sessions = c.repo.list_meetings(limit=min(max(limit, 1), 100))
        stats_map = c.repo.get_meeting_stats([m.meeting_id for m in sessions])
        items = []
        for m in sessions:
            is_live = _reconcile_if_orphaned(c, m)
            row = asdict(m)
            st = stats_map.get(m.meeting_id, {})
            inc_cnt = int(st.get("incremental_summary_count", 0))
            final_cnt = int(st.get("final_summary_count", 0))
            row.update(
                {
                    "is_actually_running": is_live,
                    "turn_count": int(st.get("turn_count", 0)),
                    "incremental_summary_count": inc_cnt,
                    "final_summary_count": final_cnt,
                    "has_incremental_summary": inc_cnt > 0,
                    "has_final_summary": final_cnt > 0,
                }
            )
            items.append(row)
        return {"meetings": items}

    @router.get("/{meeting_id}")
    async def get_meeting_detail(meeting_id: str, request: Request) -> dict:
        c = _get_container(request)
        meeting = c.repo.get_meeting(meeting_id)
        if meeting is None:
            raise HTTPException(status_code=404, detail="会议记录不存在")
        is_live = _reconcile_if_orphaned(c, meeting)
        turns = c.repo.list_turns(meeting_id)
        summaries = c.repo.list_summaries(meeting_id)
        latest_final, latest_inc = split_latest_summaries(summaries)
        return {
            "meeting": asdict(meeting),
            "is_actually_running": is_live,
            "turns": [
                {
                    "turn_id": t.turn_id,
                    "meeting_id": t.meeting_id,
                    "channel": t.channel.value,
                    "speaker_id": t.speaker_id,
                    "speaker_name": t.speaker_name,
                    "speaker_role": t.speaker_role,
                    "text": t.text,
                    "start_ms": t.start_ms,
                    "end_ms": t.end_ms,
                    "created_at": t.created_at,
                    "has_audio": bool(getattr(t, "audio_rel_path", "")),
                }
                for t in turns
            ],
            "summaries": [asdict(s) for s in summaries],
            "latest_final_summary": asdict(latest_final) if latest_final else None,
            "latest_incremental_summary": asdict(latest_inc) if latest_inc else None,
        }

    @router.post("/{meeting_id}/speakers/rename")
    async def rename_speaker(
        meeting_id: str,
        body: RenameSpeakerRequest,
        request: Request,
    ) -> dict:
        c = _get_container(request)
        if c.repo.get_meeting(meeting_id) is None:
            raise HTTPException(status_code=404, detail="会议记录不存在")
        try:
            profile = c.speaker_manager.rename_speaker(
                meeting_id=meeting_id,
                speaker_id=body.speaker_id,
                new_name=body.display_name,
                new_role=body.role,
                persist_voiceprint=body.persist_voiceprint,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        target_id = profile.speaker_id if profile else body.speaker_id
        payload = {
            "meeting_id": meeting_id,
            "speaker_id": target_id,
            "source_speaker_id": body.speaker_id,
            "merged": target_id != body.speaker_id,
            "display_name": profile.display_name if profile else body.display_name,
            "role": profile.role if profile else body.role,
            "is_registered": profile.is_registered if profile else False,
        }
        await c.event_bus.publish("speaker.renamed", payload)
        return payload

    @router.post("/{meeting_id}/summarize")
    async def summarize_meeting(
        meeting_id: str,
        body: SummarizeRequest,
        request: Request,
    ) -> dict:
        c = _get_container(request)
        meeting = c.repo.get_meeting(meeting_id)
        if meeting is None:
            raise HTTPException(status_code=404, detail="会议记录不存在")
        if body.incremental and not c.config.llm.enable_incremental_summary:
            raise HTTPException(
                status_code=400,
                detail="增量生成会议纪要开关已关闭，请先开启后再生成。",
            )
        try:
            if body.incremental:
                summary = await c.summarizer.generate_incremental(meeting_id)
            else:
                summary = await c.summarizer.generate_final(
                    meeting_id,
                    detail_level=body.detail_level,
                )
            if meeting.status == MeetingStatus.ENDED:
                _sync_archive_if_needed(c, meeting)
            payload = asdict(summary)
            await c.event_bus.publish("summary.updated", payload)
            return {"summary": payload}
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"AI 总结调用失败: {exc}") from exc

    @router.post("/{meeting_id}/summarize/stream")
    async def stream_summarize_meeting(
        meeting_id: str,
        body: SummarizeRequest,
        request: Request,
    ) -> StreamingResponse:
        c = _get_container(request)
        meeting = c.repo.get_meeting(meeting_id)
        if meeting is None:
            raise HTTPException(status_code=404, detail="会议记录不存在")

        async def event_generator():
            try:
                async for evt in c.summarizer.stream_final_sections(
                    meeting_id,
                    detail_level=body.detail_level,
                ):
                    if evt.get("event") == "done" and evt.get("summary"):
                        if meeting.status == MeetingStatus.ENDED:
                            _sync_archive_if_needed(c, meeting)
                        await c.event_bus.publish("summary.updated", evt["summary"])
                    yield f"data: {json.dumps(evt, ensure_ascii=False)}\n\n"
            except Exception as exc:
                yield f"data: {json.dumps({'event': 'error', 'error': str(exc)}, ensure_ascii=False)}\n\n"

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    @router.post("/{meeting_id}/qa/stream")
    async def stream_qa(
        meeting_id: str,
        body: AskQuestionRequest,
        request: Request,
    ) -> StreamingResponse:
        c = _get_container(request)
        if c.repo.get_meeting(meeting_id) is None:
            raise HTTPException(status_code=404, detail="会议记录不存在")

        async def event_generator():
            try:
                async for delta in c.summarizer.stream_qa(
                    meeting_id,
                    body.question,
                    source_kind=body.source_kind,
                    history=body.history,
                ):
                    yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
                yield "data: {\"done\": true}\n\n"
            except Exception as exc:
                yield f"data: {json.dumps({'error': str(exc)}, ensure_ascii=False)}\n\n"

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    @router.get("/{meeting_id}/export")
    async def export_markdown(
        meeting_id: str,
        request: Request,
        download: bool = False,
    ) -> PlainTextResponse:
        c = _get_container(request)
        meeting = c.repo.get_meeting(meeting_id)
        if meeting is None:
            raise HTTPException(status_code=404, detail="会议记录不存在")
        turns = c.repo.list_turns(meeting_id)
        summaries = c.repo.list_summaries(meeting_id)
        markdown_text = build_meeting_markdown(meeting, turns, summaries)
        headers = None
        if download:
            filename = build_export_filename(meeting)
            ascii_fallback = f"meeting_{meeting.meeting_id}.md"
            encoded_name = quote(filename, safe="")
            headers = {
                "Content-Disposition": (
                    f'attachment; filename="{ascii_fallback}"; filename*=UTF-8\'\'{encoded_name}'
                )
            }
        return PlainTextResponse(
            markdown_text,
            media_type="text/markdown; charset=utf-8",
            headers=headers,
        )

    return router
