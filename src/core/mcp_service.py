"""Transport-agnostic MCP (Model Context Protocol) server service for meeting summaries."""

from __future__ import annotations

from dataclasses import asdict
import json
import logging
from pathlib import Path
import re
from typing import Any, Awaitable, Callable, Literal, Optional

from src.core.mcp_schemas import (
    MCP_RESOURCE_DEFINITIONS,
    MCP_RESOURCE_TEMPLATES,
    MCP_TOOL_DEFINITIONS,
)
from src.core.meeting_exporter import save_meeting_archive, split_latest_summaries
from src.core.merged_qa import PreferSummaryKind, build_merged_summaries
from src.core.summarizer import MeetingSummarizer
from src.shared.interfaces import StorageRepo
from src.shared.models import MeetingSession, MeetingStatus, MeetingSummary

logger = logging.getLogger(__name__)

SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-03-26"

SummaryQueryType = Literal["auto", "final", "incremental", "both"]

_RESOURCE_URI_RE = re.compile(
    r"^meeting://(?P<meeting_id>[^/]+)/summary/(?P<summary_type>final|incremental|auto|both)$"
)


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _jsonrpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _tool_text_result(
    text: str,
    structured: Optional[dict[str, Any]] = None,
    is_error: bool = False,
) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "content": [{"type": "text", "text": text}],
        "isError": is_error,
    }
    if structured is not None:
        payload["structuredContent"] = structured
    return payload


def _summary_to_dict(summary: MeetingSummary) -> dict[str, Any]:
    return {
        "meeting_id": summary.meeting_id,
        "summary_type": "incremental" if summary.is_incremental else "final",
        "is_incremental": summary.is_incremental,
        "model_used": summary.model_used,
        "provider_used": summary.provider_used,
        "turn_count_covered": summary.turn_count_covered,
        "created_at": summary.created_at,
        "content_markdown": summary.content_markdown,
    }


def _format_summary_header(meeting: MeetingSession, summary: MeetingSummary, label: str) -> str:
    return (
        f"## {label}｜{meeting.title}\n"
        f"- 会议ID: `{meeting.meeting_id}`\n"
        f"- 状态: {meeting.status.value}\n"
        f"- 模型: `{summary.model_used}` | 覆盖发言: {summary.turn_count_covered} 条 | 生成时间: {summary.created_at}\n\n"
        f"{summary.content_markdown}"
    )


class MeetingMcpService:
    """Exposes meeting summaries, incremental updates, and transcripts via MCP JSON-RPC 2.0."""

    def __init__(
        self,
        repo: StorageRepo,
        summarizer: MeetingSummarizer,
        export_dir: str | Path,
        active_session_getter: Optional[Callable[[], Optional[MeetingSession]]] = None,
        summary_updated_publisher: Optional[Callable[[dict[str, Any]], Awaitable[None]]] = None,
        server_name: str = "ai-meeting-summary",
        server_version: str = "0.1.0",
    ) -> None:
        self._repo = repo
        self._summarizer = summarizer
        self._export_dir = Path(export_dir)
        self._active_session_getter = active_session_getter
        self._summary_updated_publisher = summary_updated_publisher
        self._server_name = server_name
        self._server_version = server_version

    @property
    def server_name(self) -> str:
        """Return the configured MCP server identifier."""
        return self._server_name

    @staticmethod
    def get_tool_definitions() -> list[dict[str, Any]]:
        """Return MCP tool definitions compatible with tools/list."""
        return MCP_TOOL_DEFINITIONS

    @staticmethod
    def get_resource_definitions() -> list[dict[str, Any]]:
        return MCP_RESOURCE_DEFINITIONS

    @staticmethod
    def get_resource_templates() -> list[dict[str, Any]]:
        return MCP_RESOURCE_TEMPLATES

    async def handle_jsonrpc_message(self, payload: Any) -> Optional[dict[str, Any]]:
        """Dispatch a single JSON-RPC 2.0 request or notification."""
        if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
            req_id = payload.get("id") if isinstance(payload, dict) else None
            return _jsonrpc_error(req_id, -32600, "Invalid Request: expected JSON-RPC 2.0 object")

        req_id = payload.get("id")
        is_notification = "id" not in payload or req_id is None
        method = payload.get("method")
        params = payload.get("params") or {}

        if not isinstance(method, str) or not method:
            return None if is_notification else _jsonrpc_error(req_id, -32600, "Invalid method")
        if not isinstance(params, dict):
            return None if is_notification else _jsonrpc_error(req_id, -32602, "params must be an object")

        if method.startswith("notifications/"):
            return None

        try:
            result = await self._dispatch_method(method, params)
        except KeyError as exc:
            return None if is_notification else _jsonrpc_error(req_id, -32601, f"Method not found: {exc.args[0]}")
        except ValueError as exc:
            return None if is_notification else _jsonrpc_error(req_id, -32602, str(exc))
        except Exception as exc:
            logger.exception("MCP internal error handling %s", method)
            return None if is_notification else _jsonrpc_error(req_id, -32603, f"Internal error: {exc}")

        return None if is_notification else _jsonrpc_result(req_id, result)

    async def _dispatch_method(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            requested = str(params.get("protocolVersion") or "").strip()
            protocol_version = (
                requested if requested in SUPPORTED_PROTOCOL_VERSIONS else DEFAULT_PROTOCOL_VERSION
            )
            return {
                "protocolVersion": protocol_version,
                "capabilities": {
                    "tools": {"listChanged": False},
                    "resources": {"subscribe": False, "listChanged": False},
                },
                "serverInfo": {
                    "name": self._server_name,
                    "version": self._server_version,
                },
            }

        if method == "ping":
            return {}

        if method == "tools/list":
            return {"tools": self.get_tool_definitions()}

        if method == "tools/call":
            name = params.get("name")
            arguments = params.get("arguments") or {}
            if not isinstance(name, str) or not name.strip():
                raise ValueError("tools/call requires non-empty tool 'name'")
            if not isinstance(arguments, dict):
                raise ValueError("tools/call 'arguments' must be an object")
            return await self.call_tool(name.strip(), arguments)

        if method == "resources/list":
            return {"resources": self.get_resource_definitions()}

        if method == "resources/templates/list":
            return {"resourceTemplates": self.get_resource_templates()}

        if method == "resources/read":
            uri = str(params.get("uri") or "").strip()
            if not uri:
                raise ValueError("resources/read requires non-empty 'uri'")
            return await self.read_resource(uri)

        raise KeyError(method)

    async def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Execute a named MCP tool and wrap domain errors with isError=True."""
        try:
            if name == "list_meetings":
                return self._tool_list_meetings(arguments)
            if name == "get_meeting_summary":
                return await self._tool_get_meeting_summary(arguments)
            if name == "generate_meeting_summary":
                return await self._tool_generate_meeting_summary(arguments)
            if name == "get_meeting_transcript":
                return self._tool_get_meeting_transcript(arguments)
            if name == "get_merged_summaries":
                return self._tool_get_merged_summaries(arguments)
            return _tool_text_result(f"未知 MCP 工具: {name}", is_error=True)
        except Exception as exc:
            return _tool_text_result(f"调用工具 `{name}` 失败: {exc}", is_error=True)

    async def read_resource(self, uri: str) -> dict[str, Any]:
        match = _RESOURCE_URI_RE.match(uri)
        if not match:
            raise ValueError(f"Unsupported meeting resource URI: {uri}")
        raw_mid = match.group("meeting_id")
        summary_type = match.group("summary_type")
        meeting_id = None if raw_mid == "latest" else raw_mid
        res = await self._tool_get_meeting_summary(
            {"meeting_id": meeting_id, "summary_type": summary_type, "generate_if_missing": False}
        )
        if res.get("isError"):
            raise ValueError(res["content"][0]["text"])
        return {
            "contents": [
                {
                    "uri": uri,
                    "mimeType": "text/markdown",
                    "text": res["content"][0]["text"],
                }
            ]
        }

    def _is_live_meeting(self, meeting: MeetingSession) -> bool:
        if self._active_session_getter is not None:
            active = self._active_session_getter()
            return bool(
                active is not None
                and active.meeting_id == meeting.meeting_id
                and active.status in (MeetingStatus.RUNNING, MeetingStatus.STOPPING)
            )
        return meeting.status in (MeetingStatus.RUNNING, MeetingStatus.STOPPING)

    def _resolve_target_meeting(self, meeting_id: Optional[str]) -> MeetingSession:
        cleaned = (meeting_id or "").strip()
        if cleaned and cleaned != "latest":
            meeting = self._repo.get_meeting(cleaned)
            if meeting is None:
                raise ValueError(f"未找到会议记录: {cleaned}")
            return meeting

        if self._active_session_getter is not None:
            active = self._active_session_getter()
            if active is not None:
                return active

        meetings = self._repo.list_meetings(limit=1)
        if not meetings:
            raise ValueError("当前没有任何会议记录。")
        return meetings[0]

    def _tool_list_meetings(self, args: dict[str, Any]) -> dict[str, Any]:
        raw_limit = args.get("limit", 20)
        try:
            limit = min(max(int(raw_limit), 1), 100)
        except (TypeError, ValueError) as exc:
            raise ValueError("limit 必须为整数") from exc
        query = str(args.get("query") or "").strip().lower()
        only_with_summary = bool(args.get("only_with_summary", False))

        fetch_limit = 100 if (query or only_with_summary) else limit
        sessions = self._repo.list_meetings(limit=fetch_limit)
        stats_map = self._repo.get_meeting_stats([s.meeting_id for s in sessions])

        items: list[dict[str, Any]] = []
        for s in sessions:
            st = stats_map.get(s.meeting_id, {})
            inc_cnt = int(st.get("incremental_summary_count", 0))
            final_cnt = int(st.get("final_summary_count", 0))
            if only_with_summary and inc_cnt == 0 and final_cnt == 0:
                continue
            if query:
                haystack = f"{s.meeting_id} {s.title} {s.external_meeting_code or ''}".lower()
                if query not in haystack:
                    continue
            items.append(
                {
                    "meeting_id": s.meeting_id,
                    "title": s.title,
                    "status": s.status.value,
                    "is_actually_running": self._is_live_meeting(s),
                    "started_at": s.started_at,
                    "ended_at": s.ended_at,
                    "turn_count": int(st.get("turn_count", 0)),
                    "has_final_summary": final_cnt > 0,
                    "has_incremental_summary": inc_cnt > 0,
                    "final_summary_count": final_cnt,
                    "incremental_summary_count": inc_cnt,
                }
            )
            if len(items) >= limit:
                break

        summary_json = json.dumps({"meetings": items}, ensure_ascii=False, indent=2)
        return _tool_text_result(
            f"共找到 {len(items)} 场会议记录：\n```json\n{summary_json}\n```",
            structured={"meetings": items, "count": len(items)},
        )

    async def _generate_and_sync(
        self,
        meeting: MeetingSession,
        summary_type: Literal["final", "incremental"],
        detail_level: Optional[str] = None,
    ) -> MeetingSummary:
        if summary_type == "incremental":
            summary = await self._summarizer.generate_incremental(meeting.meeting_id)
        else:
            summary = await self._summarizer.generate_final(
                meeting.meeting_id,
                detail_level=detail_level,
            )

        if not self._is_live_meeting(meeting) and meeting.status == MeetingStatus.ENDED:
            turns = self._repo.list_turns(meeting.meeting_id)
            summaries = self._repo.list_summaries(meeting.meeting_id)
            if turns or summaries:
                save_meeting_archive(self._export_dir, meeting, turns, summaries)

        if self._summary_updated_publisher is not None:
            await self._summary_updated_publisher(asdict(summary))
        return summary

    async def _tool_get_meeting_summary(self, args: dict[str, Any]) -> dict[str, Any]:
        meeting = self._resolve_target_meeting(args.get("meeting_id"))
        summary_type = str(args.get("summary_type") or "auto").strip()
        if summary_type not in ("auto", "final", "incremental", "both"):
            raise ValueError("summary_type 必须是 auto / final / incremental / both 之一")

        generate_if_missing = bool(args.get("generate_if_missing", False))
        detail_level = args.get("detail_level")
        if detail_level is not None:
            detail_level = str(detail_level).strip() or None

        summaries = self._repo.list_summaries(meeting.meeting_id)
        latest_final, latest_inc = split_latest_summaries(summaries)
        is_live = self._is_live_meeting(meeting)

        if generate_if_missing:
            if summary_type in ("final", "both") and (
                latest_final is None or not latest_final.content_markdown.strip()
            ):
                latest_final = await self._generate_and_sync(meeting, "final", detail_level)
            if summary_type in ("incremental", "both"):
                latest_inc = await self._generate_and_sync(meeting, "incremental")
            if summary_type == "auto" and latest_final is None and latest_inc is None:
                target_kind: Literal["final", "incremental"] = "incremental" if is_live else "final"
                generated = await self._generate_and_sync(meeting, target_kind, detail_level)
                if target_kind == "incremental":
                    latest_inc = generated
                else:
                    latest_final = generated

        if summary_type == "both":
            sections: list[str] = []
            if latest_final is not None:
                sections.append(_format_summary_header(meeting, latest_final, "完整会议纪要"))
            if latest_inc is not None:
                sections.append(_format_summary_header(meeting, latest_inc, "实时增量纪要"))
            if not sections:
                return _tool_text_result(
                    f"会议「{meeting.title}」({meeting.meeting_id}) 尚未生成任何完整或增量纪要。",
                    is_error=True,
                )
            return _tool_text_result(
                "\n\n---\n\n".join(sections),
                structured={
                    "meeting_id": meeting.meeting_id,
                    "title": meeting.title,
                    "status": meeting.status.value,
                    "is_actually_running": is_live,
                    "final_summary": _summary_to_dict(latest_final) if latest_final else None,
                    "incremental_summary": _summary_to_dict(latest_inc) if latest_inc else None,
                },
            )

        selected: Optional[MeetingSummary] = None
        fallback_used = False
        if summary_type == "final":
            selected = latest_final
        elif summary_type == "incremental":
            selected = latest_inc
        else:
            if latest_final is not None and latest_final.content_markdown.strip():
                selected = latest_final
            elif latest_inc is not None and latest_inc.content_markdown.strip():
                selected = latest_inc
                fallback_used = True

        if selected is None:
            type_label = (
                "完整会议纪要"
                if summary_type == "final"
                else ("实时增量纪要" if summary_type == "incremental" else "会议纪要")
            )
            return _tool_text_result(
                f"会议「{meeting.title}」({meeting.meeting_id}) 暂无{type_label}。"
                "可传入 generate_if_missing=true 或调用 generate_meeting_summary 生成。",
                is_error=True,
            )

        label = "实时增量纪要" if selected.is_incremental else "完整会议纪要"
        if fallback_used:
            label = f"{label}（无完整纪要，已自动降级）"
        return _tool_text_result(
            _format_summary_header(meeting, selected, label),
            structured={
                **_summary_to_dict(selected),
                "title": meeting.title,
                "status": meeting.status.value,
                "is_actually_running": is_live,
                "fallback_used": fallback_used,
            },
        )

    async def _tool_generate_meeting_summary(self, args: dict[str, Any]) -> dict[str, Any]:
        meeting = self._resolve_target_meeting(args.get("meeting_id"))
        summary_type = str(args.get("summary_type") or "incremental").strip()
        if summary_type not in ("final", "incremental"):
            raise ValueError("generate_meeting_summary 的 summary_type 必须是 incremental 或 final")
        detail_level = args.get("detail_level")
        if detail_level is not None:
            detail_level = str(detail_level).strip() or None

        summary = await self._generate_and_sync(
            meeting,
            "incremental" if summary_type == "incremental" else "final",
            detail_level=detail_level,
        )
        label = "实时增量纪要（已生成/刷新）" if summary.is_incremental else "完整会议纪要（已生成）"
        return _tool_text_result(
            _format_summary_header(meeting, summary, label),
            structured={
                **_summary_to_dict(summary),
                "title": meeting.title,
                "status": meeting.status.value,
                "is_actually_running": self._is_live_meeting(meeting),
            },
        )

    def _tool_get_meeting_transcript(self, args: dict[str, Any]) -> dict[str, Any]:
        meeting = self._resolve_target_meeting(args.get("meeting_id"))
        speaker_filter = str(args.get("speaker_name") or "").strip().lower()
        offset = max(0, int(args.get("offset", 0)))
        limit = min(max(int(args.get("limit", 100)), 1), 500)

        turns = self._repo.list_turns(meeting.meeting_id)
        if speaker_filter:
            turns = [
                t
                for t in turns
                if speaker_filter in t.speaker_name.lower()
                or speaker_filter in t.speaker_role.lower()
            ]
        total = len(turns)
        sliced = turns[offset : offset + limit]
        lines = [t.format_for_llm() for t in sliced]
        header = (
            f"## 分角色逐字稿｜{meeting.title}\n"
            f"- 会议ID: `{meeting.meeting_id}` | 匹配总数: {total} | 当前返回: {len(sliced)} (offset={offset})\n\n"
        )
        body = "\n".join(f"- {line}" for line in lines) if lines else "_暂无匹配发言记录_"
        return _tool_text_result(
            header + body,
            structured={
                "meeting_id": meeting.meeting_id,
                "title": meeting.title,
                "total": total,
                "offset": offset,
                "count": len(sliced),
                "turns": [
                    {
                        "turn_id": t.turn_id,
                        "speaker_id": t.speaker_id,
                        "speaker_name": t.speaker_name,
                        "speaker_role": t.speaker_role,
                        "text": t.text,
                        "start_ms": t.start_ms,
                        "end_ms": t.end_ms,
                    }
                    for t in sliced
                ],
            },
        )

    def _tool_get_merged_summaries(self, args: dict[str, Any]) -> dict[str, Any]:
        raw_ids = args.get("meeting_ids")
        if not isinstance(raw_ids, list) or not raw_ids:
            raise ValueError("meeting_ids 必须是非空会议 ID 数组")
        meeting_ids = [str(item).strip() for item in raw_ids if str(item).strip()][:20]
        if not meeting_ids:
            raise ValueError("meeting_ids 不能为空")

        prefer_kind = str(args.get("prefer_kind") or "auto").strip()
        if prefer_kind not in ("auto", "prefer_incremental", "final", "incremental"):
            raise ValueError("prefer_kind 必须是 auto / prefer_incremental / final / incremental")

        merged = build_merged_summaries(
            self._repo,
            meeting_ids,
            prefer_kind=prefer_kind,  # type: ignore[arg-type]
        )
        if not merged.sources:
            return _tool_text_result(
                "所选会议均无可用纪要或逐字稿内容。",
                structured={"sources": [], "skipped": merged.skipped, "truncated": merged.truncated},
                is_error=True,
            )
        return _tool_text_result(
            merged.merged_markdown,
            structured={
                "sources": [asdict(src) for src in merged.sources],
                "skipped": merged.skipped,
                "truncated": merged.truncated,
            },
        )
