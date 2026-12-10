"""REST and SSE endpoints for voice Q&A capture and multi-meeting merged summary Q&A."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
import json
from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.api.container import AppContainer
from src.api.qa_schemas import QaHistoryTurn
from src.core.merged_qa import PreferSummaryKind, SourceKind, build_merged_summaries, stream_merged_qa
from src.shared.models import AudioChannel


class VoiceQaStartRequest(BaseModel):
    channel: Literal["remote_loopback", "local_mic"] = "remote_loopback"


class MergedPreviewRequest(BaseModel):
    meeting_ids: list[str] = Field(min_length=1, max_length=20)
    prefer_kind: PreferSummaryKind = "auto"
    source_overrides: dict[str, SourceKind] = Field(default_factory=dict)


class MergedQaRequest(BaseModel):
    meeting_ids: list[str] = Field(min_length=1, max_length=20)
    question: str = Field(min_length=1, max_length=1000)
    prefer_kind: PreferSummaryKind = "auto"
    source_overrides: dict[str, SourceKind] = Field(default_factory=dict)
    history: list[QaHistoryTurn] = Field(default_factory=list, max_length=40)


def _get_container(request: Request) -> AppContainer:
    return request.app.state.container


def create_qa_router() -> APIRouter:
    router = APIRouter(tags=["qa"])

    @router.post("/api/qa/voice/start")
    async def start_voice_qa(body: VoiceQaStartRequest, request: Request) -> dict:
        c = _get_container(request)
        channel = (
            AudioChannel.LOCAL_MIC
            if body.channel == "local_mic"
            else AudioChannel.REMOTE_LOOPBACK
        )
        try:
            return c.qa_voice_recorder.start(pipeline=c.pipeline, channel=channel)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"启动语音提问录音失败: {exc}") from exc

    @router.post("/api/qa/voice/stop")
    async def stop_voice_qa(request: Request) -> dict:
        c = _get_container(request)
        try:
            return await asyncio.to_thread(
                c.qa_voice_recorder.stop_and_transcribe,
                c.asr_engine,
                c.speech_gate,
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"语音提问识别失败: {exc}") from exc

    @router.post("/api/qa/voice/cancel")
    async def cancel_voice_qa(request: Request) -> dict:
        c = _get_container(request)
        if c.qa_voice_recorder.is_recording:
            c.qa_voice_recorder.cancel()
        return {"ok": True}

    @router.post("/api/meetings/merged/preview")
    async def preview_merged_summaries(body: MergedPreviewRequest, request: Request) -> dict:
        c = _get_container(request)
        try:
            res = build_merged_summaries(
                repo=c.repo,
                meeting_ids=body.meeting_ids,
                prefer_kind=body.prefer_kind,
                source_overrides=body.source_overrides,
            )
            return {
                "merged_markdown": res.merged_markdown,
                "sources": [asdict(s) for s in res.sources],
                "skipped": res.skipped,
                "truncated": res.truncated,
            }
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @router.post("/api/meetings/merged/qa/stream")
    async def stream_merged_meeting_qa(body: MergedQaRequest, request: Request) -> StreamingResponse:
        c = _get_container(request)
        try:
            build_merged_summaries(
                repo=c.repo,
                meeting_ids=body.meeting_ids,
                prefer_kind=body.prefer_kind,
                source_overrides=body.source_overrides,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        async def event_generator():
            try:
                async for delta in stream_merged_qa(
                    llm=c.summarizer.llm_provider,
                    repo=c.repo,
                    meeting_ids=body.meeting_ids,
                    question=body.question,
                    prefer_kind=body.prefer_kind,
                    source_overrides=body.source_overrides,
                    history=body.history,
                ):
                    yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
                yield 'data: {"done": true}\n\n'
            except Exception as exc:
                yield f"data: {json.dumps({'error': str(exc)}, ensure_ascii=False)}\n\n"

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    return router
