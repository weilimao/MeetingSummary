# 业务模块说明：会议实时增量与分段总结 (meeting_summarizer)

> **所属业务域**: Meeting Summarization  
> **维护状态**: 活跃维护 (Active)  
> **最后更新日期**: 2026-12-08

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

<!-- FEATURE_LIST_END -->

---

## 4. 关键设计、类与核心接口 (Core Interfaces & Domain Models)

| 分类 (Type) | 符号/类名 (Symbol / Class) | 代码路径 (Code Path) | 职责简述 (Role) |
| :--- | :--- | :--- | :--- |
<!-- SYMBOL_TABLE_START -->
| 纪要编排器 | `MeetingSummarizer` (`generate_incremental`, `generate_final`, `stream_final_sections`, `stream_qa`, `llm_provider`) | `src/core/summarizer.py` | 协调游标增量纪要、多阶段分章节终版纪要流式生成及单场问答（支持 `turns`/`final`/`incremental`） |
| 跨会议合并问答 | `build_merged_summaries`, `stream_merged_qa`, `MergedSummarySource`, `MergedSummariesResult` | `src/core/merged_qa.py`, `src/api/routes_qa.py` | 多场合并（支持逐字稿自动回退、`prefer_incremental` 策略及 `source_overrides` 双纪要单场覆盖）与联合问答 |
| 纯增量辅助 | `IncrementalPromptConfig`, `select_uncovered_turns`, `split_incremental_batches`, `extract_overlap_turns`, `trim_previous_summary`, `build_incremental_delta_prompts`, `format_incremental_segment`, `append_incremental_markdown` | `src/core/incremental_summarizer.py` | 未覆盖发言筛选、边界衔接滑窗、前序纪要字符预算裁剪与确定性拼接 |
| 终版分段编排 | `DETAIL_PROFILES`, `split_dialogue_chunks`, `build_chunk_digest_prompts`, `build_section_specs` | `src/core/summary_sections.py` | 长会议分片提炼与 4 阶段深度终版纪要提示词构建 |
| 持久化游标 | `SqliteStorageRepo.save_summary`, `SqliteStorageRepo.get_latest_incremental_state` | `src/adapters/sqlite_repo.py` | 持久化纪要及 `covered_turn_ids_json` 游标并兼容迁移旧库 |
<!-- SYMBOL_TABLE_END -->

---

## 5. 模块依赖与外部交互 (Dependencies & Interactions)

- **上游调用方 (Inbound Callers)**:
  - [`MeetingPipeline._auto_summary_loop`](file:///e:/GPT/TXHYMeetingSummary/src/core/meeting_pipeline.py)（会中定时自动触发增量纪要）
  - [`routes_meeting.summarize_meeting`](file:///e:/GPT/TXHYMeetingSummary/src/api/routes_meeting.py) / `stream_summarize_meeting` / `stream_qa`（HTTP/SSE 接口触发）
- **下游依赖组件 (Outbound Dependencies)**:
  - `LLMProvider`（`OpenAILLMProvider` / `AnthropicLLMProvider`）
  - `StorageRepo`（`SqliteStorageRepo`）
  - `LLMConfig`（`src/shared/config.py` 中的 `incremental_*` 与 `summary_detail_level` 配置）
- **跨模块交互规范**:
  - 严禁直接读取其他业务模块的私有状态，须通过公开 Service 接口或领域事件通信。

---

## 6. 模块变更历史 (Change History)

<!-- MODULE_CHANGELOG_START -->
- `2026-12-08`: 实现业务功能点【逐字稿自动回退合并与双纪要来源选择】。
- `2026-12-08`: 实现业务功能点【跨会议多选纪要合并与流式联合问答】。
- `2026-12-08`: 实现业务功能点【纯增量游标纪要生成与有界上下文拼接】。
- `2026-12-08`: 初始化业务模块架构说明文档。
<!-- MODULE_CHANGELOG_END -->
