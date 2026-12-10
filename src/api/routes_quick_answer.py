"""REST and SSE endpoints for standalone AI Quick Answer remote listening."""

from __future__ import annotations

import json
from typing import Literal, Optional
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from src.api.container import AppContainer
from src.core.quick_answer import stream_quick_answer


class QuickAnswerStreamRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)
    meeting_id: Optional[str] = Field(default=None, max_length=64)
    include_meeting_context: bool = False
    source_kind: Literal["turns", "final", "incremental"] = "turns"
    response_style: Literal["concise", "detailed"] = "concise"
    role_name: Optional[str] = Field(default=None, max_length=64)
    role_prompt: Optional[str] = Field(default=None, max_length=1000)


class UpdateQuickAnswerConfigRequest(BaseModel):
    role_name: str = Field(default="", max_length=64)
    role_prompt: str = Field(default="", max_length=1000)


def _get_container(request: Request) -> AppContainer:
    return request.app.state.container


def create_quick_answer_router() -> APIRouter:
    router = APIRouter(prefix="/api/quick-answer", tags=["quick-answer"])

    @router.get("/status")
    async def get_quick_answer_status(request: Request) -> dict:
        c = _get_container(request)
        return c.quick_answer_listener.get_status()

    @router.post("/start")
    async def start_quick_answer_listening(request: Request) -> dict:
        c = _get_container(request)
        try:
            return await c.quick_answer_listener.start()
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"开启远程监听失败: {exc}") from exc

    @router.post("/stop")
    async def stop_quick_answer_listening(request: Request) -> dict:
        c = _get_container(request)
        return await c.quick_answer_listener.stop()

    @router.get("/config")
    async def get_quick_answer_config(request: Request) -> dict:
        c = _get_container(request)
        return {
            "role_name": c.config.quick_answer.role_name,
            "role_prompt": c.config.quick_answer.role_prompt,
        }

    @router.put("/config")
    async def update_quick_answer_config(
        body: UpdateQuickAnswerConfigRequest,
        request: Request,
    ) -> dict:
        c = _get_container(request)
        c.config.quick_answer.role_name = body.role_name.strip()
        c.config.quick_answer.role_prompt = body.role_prompt.strip()
        c.persist_config()
        return {
            "ok": True,
            "role_name": c.config.quick_answer.role_name,
            "role_prompt": c.config.quick_answer.role_prompt,
        }

    @router.post("/stream")
    async def stream_quick_answer_endpoint(
        body: QuickAnswerStreamRequest,
        request: Request,
    ) -> StreamingResponse:
        c = _get_container(request)
        effective_role_name = (
            body.role_name.strip()
            if body.role_name is not None
            else c.config.quick_answer.role_name
        )
        effective_role_prompt = (
            body.role_prompt.strip()
            if body.role_prompt is not None
            else c.config.quick_answer.role_prompt
        )

        async def event_generator():
            try:
                async for delta in stream_quick_answer(
                    llm=c.summarizer.llm_provider,
                    repo=c.repo,
                    question=body.question,
                    meeting_id=body.meeting_id,
                    include_meeting_context=body.include_meeting_context,
                    source_kind=body.source_kind,
                    response_style=body.response_style,
                    role_name=effective_role_name,
                    role_prompt=effective_role_prompt,
                ):
                    yield f"data: {json.dumps({'delta': delta}, ensure_ascii=False)}\n\n"
                yield 'data: {"done": true}\n\n'
            except Exception as exc:
                yield f"data: {json.dumps({'error': str(exc)}, ensure_ascii=False)}\n\n"

        return StreamingResponse(event_generator(), media_type="text/event-stream")

    return router
