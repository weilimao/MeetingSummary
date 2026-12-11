"""WebSocket endpoint broadcasting real-time transcript, speaker, and summary events."""

from __future__ import annotations

import asyncio
import logging
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from src.shared.event_bus import DomainEvent

logger = logging.getLogger(__name__)

STREAM_TOPICS = (
    "transcript.turn",
    "summary.updated",
    "speaker.renamed",
    "meeting.status",
    "meeting.title_updated",
    "meeting.auto_naming_finished",
    "audio.level",
    "audio.channels",
    "pipeline.error",
    "quick_answer.status",
    "quick_answer.level",
    "quick_answer.transcript",
)


def create_ws_router() -> APIRouter:
    router = APIRouter()

    @router.websocket("/ws/events")
    async def stream_events(websocket: WebSocket) -> None:
        await websocket.accept()
        bus = websocket.app.state.container.event_bus
        outbound: asyncio.Queue[dict] = asyncio.Queue(maxsize=256)

        async def _on_event(event: DomainEvent) -> None:
            msg = {
                "topic": event.topic,
                "payload": event.payload,
                "timestamp": event.timestamp,
            }
            if outbound.full():
                try:
                    outbound.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            await outbound.put(msg)

        unsubs = [bus.subscribe(topic, _on_event) for topic in STREAM_TOPICS]

        async def _sender() -> None:
            while True:
                msg = await outbound.get()
                await websocket.send_json(msg)

        sender_task = asyncio.create_task(_sender())
        try:
            while True:
                await websocket.receive_text()
        except WebSocketDisconnect:
            pass
        except Exception:
            logger.debug("WebSocket disconnected unexpectedly", exc_info=True)
        finally:
            sender_task.cancel()
            for unsub in unsubs:
                unsub()

    return router
