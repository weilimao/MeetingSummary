# 业务模块说明：MCP 外部 AI 接入服务 (meeting_mcp)

> **所属业务域**: MCP Integration  
> **维护状态**: 活跃维护 (Active)  
> **最后更新日期**: 2026-12-09

---

## 1. 模块定位与业务职责 (Module Scope & Responsibility)
提供零依赖 JSON-RPC 2.0 MCP 协议核心、Streamable HTTP (/mcp) 与独立 Stdio 命令行入口，供外部 AI 客户端读取或触发完整/增量会议纪要及逐字稿。

---

## 2. 核心业务流程与交互时序 (Business Flow & Sequence)

```mermaid
sequenceDiagram
    autonumber
    actor Client as 外部 AI 客户端 (Antigravity / Cursor / Claude)
    participant Transport as routes_mcp (POST /mcp) / mcp_stdio
    participant MCP as MeetingMcpService
    participant Repo as SqliteStorageRepo
    participant Sum as MeetingSummarizer

    Client->>Transport: JSON-RPC 2.0 (initialize / tools/call)
    Transport->>MCP: handle_jsonrpc_message(payload)
    alt get_meeting_summary / list_meetings / get_meeting_transcript
        MCP->>Repo: get_meeting / list_summaries / list_turns
        Repo-->>MCP: 会议元数据与完整/增量纪要
    else generate_meeting_summary 或 generate_if_missing=true
        MCP->>Sum: generate_incremental / generate_final
        Sum-->>MCP: 最新 MeetingSummary
        MCP-->>Transport: 同步归档并广播 summary.updated
    end
    MCP-->>Transport: 返回 Markdown 正文与 structuredContent
    Transport-->>Client: HTTP 200 JSON / Stdout JSON-RPC 响应
```

---

## 3. 已实现功能特性清单 (Implemented Features)

<!-- FEATURE_LIST_START -->
### Streamable HTTP 与 Stdio 双传输 MCP 纪要服务
- **实现时间**: 2026-12-09
- **业务功能概述**: 新增传输无关的 MeetingMcpService（提供 list_meetings、get_meeting_summary 支持 final/incremental/auto/both、generate_meeting_summary、get_meeting_transcript、get_merged_summaries 及 meeting:// 资源），挂载 FastAPI POST/GET/DELETE /mcp 与独立 python -m src.mcp_stdio 命令行入口，支持可选 Bearer Token 校验与生成后归档/WS 推送联动。
- **核心入口/代码关联**: `src/core/mcp_service.py, src/api/routes_mcp.py, src/mcp_stdio.py, src/api/container.py, src/api/server.py, src/shared/config.py`

### 通用 MCP 服务标识统一 (ai-meeting-summary)
- **实现时间**: 2026-12-09
- **业务功能概述**: 将 MeetingMcpService 默认 server_name 及 routes_mcp GET /mcp 返回名称统一为 ai-meeting-summary，并通过只读属性 MeetingMcpService.server_name 消除重复硬编码；同步将 FastAPI title 与默认会议记录标题去平台化。
- **核心入口/代码关联**: `src/core/mcp_service.py, src/api/routes_mcp.py, src/api/server.py, src/api/routes_meeting.py, src/core/meeting_pipeline.py`

<!-- FEATURE_LIST_END -->

---

## 4. 关键设计、类与核心接口 (Core Interfaces & Domain Models)

| 分类 (Type) | 符号/类名 (Symbol / Class) | 代码路径 (Code Path) | 职责简述 (Role) |
| :--- | :--- | :--- | :--- |
<!-- SYMBOL_TABLE_START -->
| 核心协议服务 | `MeetingMcpService` (`handle_jsonrpc_message`, `call_tool`, `read_resource`) | `src/core/mcp_service.py`, `src/core/mcp_schemas.py` | 传输无关 MCP JSON-RPC 2.0 核心与 Schema 定义，提供 `list_meetings`、`get_meeting_summary`、`generate_meeting_summary`、`get_meeting_transcript`、`get_merged_summaries` 及 `meeting://` 资源读取 |
| HTTP 接入层 | `create_mcp_router`, `normalize_mcp_path` | `src/api/routes_mcp.py`, `src/api/server.py` | 挂载 Streamable HTTP `/mcp`（`POST`/`GET`/`DELETE`）与可选 Bearer Token 校验，共享实时 `AppContainer` |
| Stdio 接入层 | `build_stdio_mcp_service`, `run_stdio_loop`, `main (--mcp-stdio)` | `src/mcp_stdio.py`, `main.py` | 独立命令行 MCP 进程（源码态 `python -m src.mcp_stdio` 与打包态 `txhy-server.exe --mcp-stdio`），通过 SQLite WAL 并发读取历史与会中数据 |
| 配置与容器 | `McpConfig`, `AppContainer.mcp_service`, `get_mcp_info` | `src/shared/config.py`, `src/api/container.py`, `src/api/routes_config.py` | 提供 `mcp` 配置模型、依赖注入及 `GET /api/config/mcp` 动态连接参数暴露（自动适配 `is_frozen()` 打包态命令行） |
<!-- SYMBOL_TABLE_END -->

---

## 5. 模块依赖与外部交互 (Dependencies & Interactions)

- **上游调用方 (Inbound Callers)**:
  - 外部 MCP 客户端（通过 `POST /mcp` Streamable HTTP 或 `python -m src.mcp_stdio`）
  - [`routes_config.get_mcp_info`](file:///e:/GPT/TXHYMeetingSummary/src/api/routes_config.py)（向 Web 前端提供连接参数与工具元数据）
- **下游依赖组件 (Outbound Dependencies)**:
  - [`MeetingSummarizer`](file:///e:/GPT/TXHYMeetingSummary/src/core/summarizer.py)（触发增量或完整纪要生成）
  - [`build_merged_summaries`](file:///e:/GPT/TXHYMeetingSummary/src/core/merged_qa.py) & [`split_latest_summaries`](file:///e:/GPT/TXHYMeetingSummary/src/core/meeting_exporter.py)（双纪要拆分、多场合并与归档同步）
  - [`SqliteStorageRepo`](file:///e:/GPT/TXHYMeetingSummary/src/adapters/sqlite_repo.py)（SQLite WAL 读写持久化）
- **跨模块交互规范**:
  - 严禁直接读取其他业务模块的私有状态，须通过公开 Service 接口或领域事件通信。

---

## 6. 模块变更历史 (Change History)

<!-- MODULE_CHANGELOG_START -->
- `2026-12-09`: 实现业务功能点【通用 MCP 服务标识统一 (ai-meeting-summary)】。
- `2026-12-09`: 实现业务功能点【Streamable HTTP 与 Stdio 双传输 MCP 纪要服务】。
- `2026-12-09`: 初始化业务模块架构说明文档。
<!-- MODULE_CHANGELOG_END -->
