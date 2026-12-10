"""Static MCP tool and resource schema definitions for meeting summary access."""

from __future__ import annotations

from typing import Any


MCP_TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "list_meetings",
        "description": "列出本地记录的会议会话，返回每场会议的 ID、主题、运行状态以及是否已生成完整纪要或实时增量纪要。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "返回最大条数（1~100），默认 20。",
                    "default": 20,
                },
                "query": {
                    "type": "string",
                    "description": "可选关键词，按会议主题或会议号模糊过滤。",
                },
                "only_with_summary": {
                    "type": "boolean",
                    "description": "若为 true，仅返回已有完整纪要或增量纪要的会议。",
                    "default": False,
                },
            },
        },
    },
    {
        "name": "get_meeting_summary",
        "description": (
            "获取指定会议（默认当前正在进行或最近一场会议）的完整会议纪要或实时增量纪要。"
            "支持 summary_type: auto(优先完整，无则降级增量)、final(完整纪要)、incremental(实时增量纪要)、both(两者同时返回)。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "meeting_id": {
                    "type": "string",
                    "description": "会议 ID。不传时自动定位当前活跃或最近一场会议。",
                },
                "summary_type": {
                    "type": "string",
                    "enum": ["auto", "final", "incremental", "both"],
                    "description": "纪要类型：auto | final | incremental | both，默认 auto。",
                    "default": "auto",
                },
                "generate_if_missing": {
                    "type": "boolean",
                    "description": "目标纪要尚未生成时是否自动调用 LLM 生成后再返回，默认 false。",
                    "default": False,
                },
                "detail_level": {
                    "type": "string",
                    "enum": ["compact", "standard", "detailed", "exhaustive"],
                    "description": "仅当自动生成完整纪要时生效的详尽程度档位。",
                },
            },
        },
    },
    {
        "name": "generate_meeting_summary",
        "description": "主动生成或增量刷新指定会议的实时增量纪要（基于游标仅总结新增发言）或完整会议纪要。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "meeting_id": {
                    "type": "string",
                    "description": "会议 ID。不传时自动定位当前活跃或最近一场会议。",
                },
                "summary_type": {
                    "type": "string",
                    "enum": ["incremental", "final"],
                    "description": "生成类型：incremental（实时增量纪要）或 final（完整会议纪要），默认 incremental。",
                    "default": "incremental",
                },
                "detail_level": {
                    "type": "string",
                    "enum": ["compact", "standard", "detailed", "exhaustive"],
                    "description": "生成完整纪要时的详尽程度档位。",
                },
            },
        },
    },
    {
        "name": "get_meeting_transcript",
        "description": "读取指定会议（默认当前或最近一场）的分角色逐字稿原文，支持按发言人过滤与分页。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "meeting_id": {
                    "type": "string",
                    "description": "会议 ID。不传时自动定位当前活跃或最近一场会议。",
                },
                "speaker_name": {
                    "type": "string",
                    "description": "可选，仅返回发言人名称包含该关键词的记录。",
                },
                "offset": {
                    "type": "integer",
                    "description": "起始偏移条数，默认 0。",
                    "default": 0,
                },
                "limit": {
                    "type": "integer",
                    "description": "返回最大条数（1~500），默认 100。",
                    "default": 100,
                },
            },
        },
    },
    {
        "name": "get_merged_summaries",
        "description": "按给定顺序合并多场会议的完整纪要或增量纪要（无纪要时自动回退至原始逐字稿），返回联合上下文。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "meeting_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "需要合并的会议 ID 列表（1~20 个）。",
                },
                "prefer_kind": {
                    "type": "string",
                    "enum": ["auto", "prefer_incremental", "final", "incremental"],
                    "description": "合并来源优先级：auto(完整优先)、prefer_incremental(增量优先)、final、incremental。",
                    "default": "auto",
                },
            },
            "required": ["meeting_ids"],
        },
    },
]

MCP_RESOURCE_DEFINITIONS: list[dict[str, Any]] = [
    {
        "uri": "meeting://latest/summary/final",
        "name": "最近会议完整纪要",
        "description": "获取当前进行中或最近一场会议的最新完整会议纪要 Markdown。",
        "mimeType": "text/markdown",
    },
    {
        "uri": "meeting://latest/summary/incremental",
        "name": "最近会议实时增量纪要",
        "description": "获取当前进行中或最近一场会议的最新实时增量纪要 Markdown。",
        "mimeType": "text/markdown",
    },
]

MCP_RESOURCE_TEMPLATES: list[dict[str, Any]] = [
    {
        "uriTemplate": "meeting://{meeting_id}/summary/{summary_type}",
        "name": "指定会议纪要",
        "description": "按会议 ID 获取 final（完整）或 incremental（增量）纪要；meeting_id 可传 latest。",
        "mimeType": "text/markdown",
    }
]
