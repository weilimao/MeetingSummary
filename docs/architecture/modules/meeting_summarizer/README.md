# 业务模块说明：会议实时增量与分段总结 (meeting_summarizer)

> **所属业务域**: Meeting Summarization  
> **维护状态**: 活跃维护 (Active)  
> **最后更新日期**: 2026-12-10

---

## 1. 模块定位与业务职责 (Module Scope & Responsibility)
提供基于游标过滤、有界上下文与确定性拼接的实时增量纪要生成、分章节深度终版纪要流式输出及会议追问。

---

## 2. 核心业务流程与交互时序 (Business Flow & Sequence)

```mermaid
sequenceDiagram
    autonumber
    actor Caller as MeetingPipeline / routes_meeting
    participant Sum as MeetingSummarizer
    participant Inc as incremental_summarizer
    participant Repo as SqliteStorageRepo
    participant LLM as LLMProvider

    Note over Caller,LLM: 前置开关校验：enable_incremental_summary=True 时执行（False 则会中/停听跳过且手动接口拒绝）；会中定时循环动态检查 summary_interval_seconds(默认90s) 与 summary_min_new_turns(默认12条)
    Caller->>Sum: generate_incremental(meeting_id)
    Sum->>Repo: list_turns + get_latest_incremental_state
    Repo-->>Sum: turns + latest_inc + covered_turn_ids
    Sum->>Inc: select_uncovered_turns(...)
    alt 无新增有效发言
        Sum-->>Caller: 直接返回 latest_inc (0 次 LLM 调用)
    else 存在新增发言
        Sum->>Inc: split_incremental_batches + extract_overlap_turns
        loop 按批次增量总结
            Sum->>Inc: build_incremental_delta_prompts(新发言+有界前序+衔接窗口)
            Sum->>LLM: complete(sys_prompt, user_prompt)
            LLM-->>Sum: 仅本时段增量正文
            Sum->>Inc: format_incremental_segment + append_incremental_markdown
        end
        Sum->>Repo: save_summary(summary, covered_turn_ids)
        Sum-->>Caller: 返回累计更新后的 MeetingSummary
    end
```

---

## 3. 已实现功能特性清单 (Implemented Features)

<!-- FEATURE_LIST_START -->
### 纯增量游标纪要生成与有界上下文拼接
- **实现时间**: 2026-12-08
- **业务功能概述**: 重构实时增量纪要为基于 covered_turn_ids 游标的纯增量生成模式：仅以新增发言为主内容，辅以受控字符预算的前序纪要脉络及紧邻衔接滑窗，要求 LLM 仅输出本时段增量纪要并由服务端确定性追加拼接；无新增有效发言时短路返回，兼容旧库迁移与历史无游标纪要。
- **核心入口/代码关联**: `src/core/incremental_summarizer.py, src/core/summarizer.py, src/adapters/sqlite_repo.py, src/core/meeting_pipeline.py, src/api/routes_meeting.py`

### 跨会议多选纪要合并与流式联合问答
- **实现时间**: 2026-12-08
- **业务功能概述**: 支持按勾选顺序合并多场会议纪要（优先选取完整会议纪要，无则自动降级取实时增量纪要，支持上下文预算裁剪与跳过明细），新增 POST /api/meetings/merged/preview 与 POST /api/meetings/merged/qa/stream 实现跨会议出处溯源联合问答。
- **核心入口/代码关联**: `src/core/merged_qa.py, src/api/routes_qa.py, src/core/summarizer.py`

### 逐字稿自动回退合并与双纪要来源选择
- **实现时间**: 2026-12-08
- **业务功能概述**: 合并问答无纪要但有发言时自动回退纳入原始逐字稿，仅空会议跳过；新增 prefer_incremental 全局策略、逐场 source_overrides 及单场 stream_qa source_kind 选择，让同时拥有完整纪要与增量纪要的会议自由切换提问依据。
- **核心入口/代码关联**: `src/core/merged_qa.py, src/core/summarizer.py, src/api/routes_qa.py, src/api/routes_meeting.py`

### 结束监听自动执行最后一次增量生成与全局增量开关
- **实现时间**: 2026-12-09
- **业务功能概述**: LLMConfig 新增 enable_incremental_summary（默认 True），支持 PUT /api/config/summary 持久化开关；MeetingPipeline.stop_meeting 在排空 ASR 队列后若开关开启且存在有效发言与 API Key，自动执行最后一次游标增量生成并同步归档；关闭开关时定时循环、结束监听及 POST /summarize(incremental=True) 均不生成增量纪要。
- **核心入口/代码关联**: `src/shared/config.py, src/core/meeting_pipeline.py, src/api/routes_config.py, src/api/routes_meeting.py`

### 会议时间默认命名与结束后 AI 自动总结命名
- **实现时间**: 2026-12-09
- **业务功能概述**: 新增 src/core/meeting_naming.py 统一生成 会议 YYYY-MM-DD HH:mm 默认标题并识别静态占位名；MeetingSummarizer 新增 generate_meeting_title 优先基于纪要或采样逐字稿提炼简洁主题；routes_meeting.stop_meeting 通过 AppContainer.spawn_background_task 在停麦落库后异步生成（带 45s 超时保护）并更新会议名称、同步 .md 归档及经 ws_stream.STREAM_TOPICS 广播 `meeting.title_updated`（严格保护用户自定义名称）；当命名超时、异常、返回空值或被人工改名跳过时在 finally 广播 `meeting.auto_naming_finished` 收口状态；`PUT /api/meetings/{id}/title` 手动改名同步广播 `meeting.title_updated`。
- **核心入口/代码关联**: `src/core/meeting_naming.py, src/core/summarizer.py, src/core/meeting_pipeline.py, src/api/routes_meeting.py, src/api/ws_stream.py, src/api/container.py`

### 多轮上下文追问模式（单场与跨会议合并）
- **实现时间**: 2026-12-10
- **业务功能概述**: 新增 `src/core/qa_history.py` 与 `src/api/qa_schemas.py`，支持在单场问答（`POST /api/meetings/{id}/qa/stream`）与跨会议合并问答（`POST /api/meetings/merged/qa/stream`）中传入受限历史消息 `history`；强制白名单过滤 `user`/`assistant` 角色、清理未完成轮次、按最多 8 轮 / 12,000 字符裁剪最旧上下文，并将最新会议逐字稿或纪要注入首轮 `user` 消息；同时在 `OpenAILLMProvider` 与 `AnthropicLLMProvider` 新增原生多轮 `stream_chat` 并通过 `stream_llm_chat` 向下兼容仅实现 `stream_complete` 的自定义提供方。
- **核心入口/代码关联**: `src/core/qa_history.py, src/api/qa_schemas.py, src/adapters/llm_openai.py, src/adapters/llm_anthropic.py, src/core/summarizer.py, src/core/merged_qa.py, src/api/routes_meeting.py, src/api/routes_qa.py`

### 会后 AI 自动命名 WebSocket 实时广播与终态收口修复
- **实现时间**: 2026-12-11
- **业务功能概述**: 在 ws_stream.STREAM_TOPICS 补全 meeting.title_updated 与 meeting.auto_naming_finished 订阅转发；routes_meeting._auto_name_meeting_after_stop 增加 45s 超时保护与 finally 终态收口广播，update_meeting_title 同步广播 manual 标题更新；前端 useMeetingWorkspace 处理 meeting.auto_naming_finished、增加 autoNamingResolvedRef 消除停麦后置加载竞态并添加 5s×10 次详情轮询兜底，同步重建 frontend/dist。
- **核心入口/代码关联**: `src/api/ws_stream.py, src/api/routes_meeting.py, frontend/src/types/events.ts, frontend/src/hooks/useMeetingWorkspace.ts`

### 实时增量纪要最低条数默认 12 条与触发参数热更新
- **实现时间**: 2026-12-11
- **业务功能概述**: 将 LLMConfig.summary_min_new_turns 默认值调整为 12（与 summary_interval_seconds 默认 90 秒配套），修改 MeetingPipeline._auto_summary_loop 在每轮检测中动态读取条数与间隔阈值以支持会中热生效；GET /api/config 补全返回 summary_min_new_turns，PUT /api/config/summary 新增 summary_interval_seconds(15~3600) 与 summary_min_new_turns(1~200) 校验及持久化。
- **核心入口/代码关联**: `src/shared/config.py, config.example.yaml, src/core/meeting_pipeline.py, src/api/routes_config.py`

<!-- FEATURE_LIST_END -->

---

## 4. 关键设计、类与核心接口 (Core Interfaces & Domain Models)

| 分类 (Type) | 符号/类名 (Symbol / Class) | 代码路径 (Code Path) | 职责简述 (Role) |
| :--- | :--- | :--- | :--- |
<!-- SYMBOL_TABLE_START -->
| 纪要编排器 | `MeetingSummarizer` (`generate_incremental`, `generate_final`, `stream_final_sections`, `stream_qa`, `generate_meeting_title`, `llm_provider`) | `src/core/summarizer.py` | 协调游标增量纪要、多阶段分章节终版纪要流式生成、单场问答及会后 AI 标题提炼 |
| 默认与AI命名 | `format_default_meeting_title`, `is_default_meeting_title`, `resolve_start_meeting_title`, `sanitize_generated_title`, `STREAM_TOPICS`, `AppContainer.spawn_background_task` | `src/core/meeting_naming.py`, `src/api/routes_meeting.py`, `src/api/ws_stream.py`, `src/api/container.py` | 生成 `会议 YYYY-MM-DD HH:mm` 默认标题并在停止监听后异步调用 AI 总结生成会议名称、经 WebSocket 转发 `meeting.title_updated` / `meeting.auto_naming_finished` 并保护用户自定义标题不被覆盖 |
| 启停与定时增量调度 | `MeetingPipeline` (`stop_meeting`, `_flush_final_incremental_summary`, `_run_incremental_summary_once`, `_auto_summary_loop`), `LLMConfig` (`enable_incremental_summary`, `summary_interval_seconds`, `summary_min_new_turns`) | `src/core/meeting_pipeline.py`, `src/shared/config.py`, `src/api/routes_config.py`, `src/api/routes_meeting.py` | 会中定时增量（动态读取默认 90s / 12 条触发阈值，支持热更新）及停止监听尾声自动收口增量生成，并受 `enable_incremental_summary` 开关统一控制 |
| 跨会议合并问答 | `build_merged_summaries`, `stream_merged_qa`, `MergedSummarySource`, `MergedSummariesResult` | `src/core/merged_qa.py`, `src/api/routes_qa.py` | 多场合并（支持逐字稿自动回退、`prefer_incremental` 策略及 `source_overrides` 双纪要单场覆盖）与联合问答 |
| 纯增量辅助 | `IncrementalPromptConfig`, `select_uncovered_turns`, `split_incremental_batches`, `extract_overlap_turns`, `trim_previous_summary`, `build_incremental_delta_prompts`, `format_incremental_segment`, `append_incremental_markdown` | `src/core/incremental_summarizer.py` | 未覆盖发言筛选、边界衔接滑窗、前序纪要字符预算裁剪与确定性拼接 |
| 终版分段编排 | `DETAIL_PROFILES`, `split_dialogue_chunks`, `build_chunk_digest_prompts`, `build_section_specs` | `src/core/summary_sections.py` | 长会议分片提炼与 4 阶段深度终版纪要提示词构建 |
| 持久化游标 | `SqliteStorageRepo.save_summary`, `SqliteStorageRepo.get_latest_incremental_state` | `src/adapters/sqlite_repo.py` | 持久化纪要及 `covered_turn_ids_json` 游标并兼容迁移旧库 |
| 多轮追问上下文 | `sanitize_qa_history`, `build_qa_chat_messages`, `stream_llm_chat`, `QaHistoryTurn`, `OpenAILLMProvider.stream_chat`, `AnthropicLLMProvider.stream_chat` | `src/core/qa_history.py`, `src/api/qa_schemas.py`, `src/adapters/llm_openai.py`, `src/adapters/llm_anthropic.py` | 多轮追问历史校验、轮次/字符预算裁剪、首轮最新会议内容注入与原生多轮流式调度 |
<!-- SYMBOL_TABLE_END -->

---

## 5. 模块依赖与外部交互 (Dependencies & Interactions)

- **上游调用方 (Inbound Callers)**:
  - [`MeetingPipeline._auto_summary_loop`](file:///e:/GPT/TXHYMeetingSummary/src/core/meeting_pipeline.py) / `stop_meeting`（会中定时与结束监听收尾触发增量纪要，受 `enable_incremental_summary` 控制）
  - [`routes_meeting.summarize_meeting`](file:///e:/GPT/TXHYMeetingSummary/src/api/routes_meeting.py) / `stream_summarize_meeting` / `stream_qa`（HTTP/SSE 接口触发）
  - [`MeetingMcpService`](file:///e:/GPT/TXHYMeetingSummary/src/core/mcp_service.py)（MCP 外部客户端读取或触发完整/增量纪要生成与多场合并）
- **下游依赖组件 (Outbound Dependencies)**:
  - `LLMProvider`（`OpenAILLMProvider` / `AnthropicLLMProvider`）
  - `StorageRepo`（`SqliteStorageRepo`）
  - `LLMConfig`（`src/shared/config.py` 中的 `incremental_*` 与 `summary_detail_level` 配置）
- **跨模块交互规范**:
  - 严禁直接读取其他业务模块的私有状态，须通过公开 Service 接口或领域事件通信。

---

## 6. 模块变更历史 (Change History)

<!-- MODULE_CHANGELOG_START -->
- `2026-12-11`: 实现业务功能点【实时增量纪要最低条数默认 12 条与触发参数热更新】。
- `2026-12-11`: 实现业务功能点【会后 AI 自动命名 WebSocket 实时广播与终态收口修复】。
- `2026-12-10`: 实现业务功能点【多轮上下文追问模式（单场与跨会议合并）】。
- `2026-12-09`: 实现业务功能点【会议时间默认命名与结束后 AI 自动总结命名】。
- `2026-12-09`: 实现业务功能点【结束监听自动执行最后一次增量生成与全局增量开关】。
- `2026-12-08`: 实现业务功能点【逐字稿自动回退合并与双纪要来源选择】。
- `2026-12-08`: 实现业务功能点【跨会议多选纪要合并与流式联合问答】。
- `2026-12-08`: 实现业务功能点【纯增量游标纪要生成与有界上下文拼接】。
- `2026-12-08`: 初始化业务模块架构说明文档。
<!-- MODULE_CHANGELOG_END -->
