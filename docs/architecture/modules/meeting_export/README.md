# 业务模块说明：会议 Markdown 归档与导出 (meeting_export)

> **所属业务域**: Meeting Export  
> **维护状态**: 活跃维护 (Active)  
> **最后更新日期**: 2026-12-08

---

## 1. 模块定位与业务职责 (Module Scope & Responsibility)
生成包含会议元信息、完整/增量纪要及分角色逐字稿的 Markdown 文档，提供安全文件名构造与附件下载响应头。

---

## 2. 核心业务流程与交互时序 (Business Flow & Sequence)

```mermaid
sequenceDiagram
    autonumber
    actor Client as Web UI / API 调用方
    participant Router as routes_meeting.py
    participant Exporter as meeting_exporter.py
    participant Repo as SqliteStorageRepo

    Client->>Router: GET /api/meetings/{meeting_id}/export?download=1
    Router->>Repo: get_meeting / list_turns / list_summaries
    Repo-->>Router: 返回会话、逐字稿与纪要列表
    Router->>Exporter: build_meeting_markdown + build_export_filename
    Exporter-->>Router: 返回完整 Markdown 与安全文件名
    Router-->>Client: PlainTextResponse (text/markdown; download=1 附带 Content-Disposition)
```

---

## 3. 已实现功能特性清单 (Implemented Features)

<!-- FEATURE_LIST_START -->
### 会议级联删除与归档清理
- **实现时间**: 2026-12-08
- **业务功能概述**: 新增 `SqliteStorageRepo.delete_meeting`、`delete_meeting_archive` 与 `DELETE /api/meetings/{meeting_id}` 接口；删除已结束会话时原子级联移除发言与纪要记录并清理 `data/exports/*_{meeting_id}.md` 归档文件，正在监听中的会议返回 `409` 拦截。
- **核心入口/代码关联**: `src/adapters/sqlite_repo.py, src/core/meeting_exporter.py, src/api/routes_meeting.py`

### 导出文件名清洗与附件下载头支持
- **实现时间**: 2026-12-07
- **业务功能概述**: 提取 build_export_filename 统一构造安全 .md 文件名，并在 GET /api/meetings/{meeting_id}/export 接口增加可选 download=true 查询参数返回 UTF-8 Content-Disposition 附件头。
- **核心入口/代码关联**: `src/core/meeting_exporter.py, src/api/routes_meeting.py`

### 导出归档一键导入恢复（支持MD/TXT/JSON批量导入）
- **实现时间**: 2026-12-08
- **业务功能概述**: 新增 src/core/meeting_importer.py 与 POST /api/meetings/import，无损解析本系统导出的 .md 归档（含完整纪要、实时增量纪要及游标、分角色逐字稿与多行发言）并兼容通用 Markdown/TXT/JSON，分配独立 meeting_id 写入 SQLite 并归档至 data/exports。
- **核心入口/代码关联**: `src/core/meeting_importer.py, src/api/routes_import.py, src/api/server.py`

### 删除会议级联清理逐字稿录音目录
- **实现时间**: 2026-12-23
- **业务功能概述**: routes_meeting.delete_meeting 在清理 SQLite 级联记录与 data/exports/*.md 归档后同步调用 TurnAudioStore.delete_meeting_audio 释放 data/audio/{meeting_id}/ 磁盘空间并返回 deleted_audio_files；监听中会议仍受 409 拦截保护；Markdown 导出格式不变。
- **核心入口/代码关联**: `src/api/routes_meeting.py, src/core/turn_audio_store.py`

<!-- FEATURE_LIST_END -->

---

## 4. 关键设计、类与核心接口 (Core Interfaces & Domain Models)

| 分类 (Type) | 符号/类名 (Symbol / Class) | 代码路径 (Code Path) | 职责简述 (Role) |
| :--- | :--- | :--- | :--- |
<!-- SYMBOL_TABLE_START -->
| 核心导出函数 | `build_meeting_markdown`, `build_export_filename`, `save_meeting_archive`, `delete_meeting_archive` | `src/core/meeting_exporter.py` | 组装完整会议 Markdown、清洗安全文件名、写入与清理本地归档目录 |
| 导入解析函数 | `import_meeting_from_text`, `ImportedMeetingResult`, `create_import_router` | `src/core/meeting_importer.py`, `src/api/routes_import.py` | 无损还原导出 `.md`/`.txt`/`.json` 会议元信息、双纪要、逐字稿与增量游标并入库归档 |
| API 路由 | `export_markdown`, `delete_meeting` (`GET .../export`, `DELETE /api/meetings/{meeting_id}`) | `src/api/routes_meeting.py` | 导出完整 Markdown 与安全删除会议及其归档和逐字稿录音目录（运行中 409 拦截） |
| 持久化仓储 | `SqliteStorageRepo.delete_meeting` | `src/adapters/sqlite_repo.py` | 删除会议记录并依靠外键 `ON DELETE CASCADE` 级联清理子表 |
<!-- SYMBOL_TABLE_END -->

---

## 5. 模块依赖与外部交互 (Dependencies & Interactions)

- **上游调用方 (Inbound Callers)**:
  - 接入网关 / 控制器接口
- **下游依赖组件 (Outbound Dependencies)**:
  - 共享基础设施 / 数据库访问对象
- **跨模块交互规范**:
  - 严禁直接读取其他业务模块的私有状态，须通过公开 Service 接口或领域事件通信。

---

## 6. 模块变更历史 (Change History)

<!-- MODULE_CHANGELOG_START -->
- `2026-12-23`: 实现业务功能点【删除会议级联清理逐字稿录音目录】。
- `2026-12-08`: 实现业务功能点【导出归档一键导入恢复（支持MD/TXT/JSON批量导入）】。
- `2026-12-08`: 实现业务功能点【会议级联删除与归档清理】。
- `2026-12-07`: 实现业务功能点【导出文件名清洗与附件下载头支持】。
- `2026-12-07`: 初始化业务模块架构说明文档。
<!-- MODULE_CHANGELOG_END -->
