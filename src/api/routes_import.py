"""REST endpoint for importing exported meeting Markdown/JSON archives."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from src.api.container import AppContainer
from src.core.meeting_importer import import_meeting_from_text


class ImportFileItem(BaseModel):
    filename: str = Field(min_length=1, max_length=255)
    content: str = Field(min_length=1, max_length=5_000_000)


class ImportMeetingsRequest(BaseModel):
    files: list[ImportFileItem] = Field(min_length=1, max_length=20)


def _get_container(request: Request) -> AppContainer:
    return request.app.state.container


def create_import_router() -> APIRouter:
    router = APIRouter(tags=["meetings-import"])

    @router.post("/api/meetings/import")
    async def import_meetings(body: ImportMeetingsRequest, request: Request) -> dict:
        c = _get_container(request)
        imported: list[dict] = []
        errors: list[dict[str, str]] = []

        for item in body.files:
            try:
                res = import_meeting_from_text(
                    repo=c.repo,
                    filename=item.filename,
                    content=item.content,
                    export_dir=c.config.storage.export_dir,
                )
                imported.append(
                    {
                        "meeting_id": res.meeting.meeting_id,
                        "title": res.meeting.title,
                        "turn_count": res.turn_count,
                        "has_final_summary": res.has_final_summary,
                        "has_incremental_summary": res.has_incremental_summary,
                    }
                )
            except ValueError as exc:
                errors.append({"filename": item.filename, "error": str(exc)})
            except Exception as exc:
                errors.append({"filename": item.filename, "error": f"导入失败: {exc}"})

        if not imported:
            detail = errors[0]["error"] if errors else "未导入任何有效会议记录"
            raise HTTPException(status_code=400, detail=detail)

        return {
            "ok": True,
            "imported": imported,
            "errors": errors,
        }

    return router
