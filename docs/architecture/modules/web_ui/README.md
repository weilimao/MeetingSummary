# 业务模块说明：前端交互与 Markdown 渲染导出 (web_ui)

> **所属业务域**: Web Presentation  
> **维护状态**: 活跃维护 (Active)  
> **最后更新日期**: 2026-12-08

---

## 1. 模块定位与业务职责 (Module Scope & Responsibility)
提供分角色逐字稿展示、AI 纪要/追问 Markdown 富排版渲染、源码切换、剪贴板复制及完整归档预览与下载。

---

## 2. 核心业务流程与交互时序 (Business Flow & Sequence)

```mermaid
sequenceDiagram
    autonumber
    actor User as 参会用户
    participant UI as React 19 + Ant Design 6
    participant MD as frontend/src/utils/markdown.ts
    participant API as FastAPI (/api/meetings/*)

    User->>UI: 生成/切换纪要或点击「预览全文」
    UI->>API: 请求纪要流或 /export Markdown
    API-->>UI: 返回 Markdown 文本
    UI->>MD: renderMarkdownToHtml(markdown)
    MD-->>UI: 返回防 XSS 富排版 HTML
    UI-->>User: 全屏双栏/窄屏单列展示（支持源码切换、复制、下载）
```

---

## 3. 已实现功能特性清单 (Implemented Features)

<!-- FEATURE_LIST_START -->
### 历史记录重命名与安全级联删除
- **实现时间**: 2026-12-08
- **业务功能概述**: 在历史记录卡片增加「编辑名称」弹窗与「删除」二次确认功能（调用 `PUT /api/meetings/{id}/title` 与 `DELETE /api/meetings/{id}`），重命名同步更新顶栏标题与导出归档文件名，删除同步清理 SQLite 级联数据及归档文件并防止误删正在监听中的会议。
- **核心入口/代码关联**: `frontend/src/components/history/HistoryPanel.tsx, frontend/src/hooks/useMeetingWorkspace.ts, src/api/routes_meeting.py`

### React 19 + Ant Design 6 全屏响应式工作台
- **实现时间**: 2026-12-08
- **业务功能概述**: 基于 React 19.3.1 + TypeScript + Vite 8 + Ant Design 6.7.3 重构前端工程，取消居中窄盒限制实现 `100vw × 100dvh` 全屏布局；桌面端（`>= 1024px`）采用「逐字稿 + AI 纪要」双栏分屏工作台及多列响应式设置/历史卡片栅格，窄屏（含 375px 腾讯会议侧边栏）自动折叠为单列 4-Tab 视图；全面使用 AntD `Select`、`Segmented`、`Tabs`、`Modal`、`Alert` 替换原生控件，由 FastAPI 优先托管 `frontend/dist`。
- **核心入口/代码关联**: `frontend/src/App.tsx, frontend/src/hooks/*, frontend/src/components/*, src/api/server.py`

### 产品级设计系统与侧边栏响应式
- **实现时间**: 2026-12-08
- **业务功能概述**: 建立模块化 Design Token 样式体系（`web/styles/` 8 层拆分：`tokens` / `base` / `layout` / `components` / `overlays` / `icons` / `features` / `markdown`），统一品牌蓝视觉规范、跟随系统亮/暗色主题、CSS Mask 按钮与告警图标、对话流逐字稿及文档纸面纪要排版，并修复腾讯会议侧边栏 375px 窄屏横向溢出问题。
- **核心入口/代码关联**: `web/styles.css, web/styles/*.css, web/index.html`

### Markdown 富排版渲染、源码切换与复制导出
- **实现时间**: 2026-12-07
- **业务功能概述**: 为 AI 纪要与追问区域接入零依赖防 XSS Markdown 渲染（支持标题/列表/任务/表格/代码块/时间戳徽章及流式节流渲染），新增渲染/源码视图切换、复制 MD、复制富文本正文、导出当前纪要 .md 及完整归档预览弹窗。
- **核心入口/代码关联**: `web/markdown.js, web/summary_actions.js, web/app.js`

### CPU 低功耗散热档位与推理线程控制
- **实现时间**: 2026-12-07
- **业务功能概述**: 在「API & 声纹库」中提供 CPU 推理线程档位选择（1 线程低功耗防发热 / 2 线程均衡 / 4 线程并发），调用 `PUT /api/config/power` 热更新 ASR 与声纹模型线程数。
- **核心入口/代码关联**: `web/index.html, web/app.js, src/api/routes_config.py`

### 运行状态真实校验与僵尸会话自愈
- **实现时间**: 2026-12-07
- **业务功能概述**: 后端启动及查询时自动收口异常中断遗留的 `running/stopping` 僵尸会议并补全归档，接口返回 `is_actually_running` 运行态真值；前端基于 `is_actually_running` 渲染按钮与历史徽章，彻底解决刷新或点开旧记录后状态卡死在「监听中」的问题。
- **核心入口/代码关联**: `src/adapters/sqlite_repo.py, src/api/container.py, src/api/routes_meeting.py, web/app.js`

### 声纹录入通用姓名占位提示规范化
- **实现时间**: 2026-12-08
- **业务功能概述**: 移除声纹录入姓名输入框中硬编码的个人示例姓名，统一为通用占位提示「姓名（如：张三）」，同步更新 React 组件、兜底静态页面及 frontend/dist 构建产物。
- **核心入口/代码关联**: `frontend/src/components/settings/VoiceprintCard.tsx, web/index.html`

### LLM API Key 受控按需查看与明文切换
- **实现时间**: 2026-12-08
- **业务功能概述**: 保持 GET /api/config 默认返回脱敏 api_key_masked，新增 GET /api/config/llm/{profile_name}/key 按需接口；LlmSettingsCard 受控接管 Input.Password 眼睛按钮，点击查看时按需拉取并明文回显真实密钥，支持再次点击隐藏与档位切换重置。
- **核心入口/代码关联**: `src/api/routes_config.py, frontend/src/components/settings/LlmSettingsCard.tsx, frontend/src/api/configApi.ts`

### 本地麦克风与远端声音双通道独立开关
- **实现时间**: 2026-12-08
- **业务功能概述**: 默认全开 enable_mic 与 enable_loopback，顶栏常驻双通道 Switch 开关与实时电平条，支持待机预设与监听中动态热启停 WASAPI 流、VAD 冲刷重置回声能量，新增 PUT /api/config/audio 与 audio.channels WebSocket 同步，并在未开任何通道时拦截启动会议。
- **核心入口/代码关联**: `frontend/src/components/layout/TopControlBar.tsx, frontend/src/App.tsx, src/core/audio_capture.py, src/core/vad_segmenter.py, src/core/meeting_pipeline.py, src/api/routes_config.py`

### 远程语音提问自动发送、多选合并问答与保存横幅快捷改名
- **实现时间**: 2026-12-08
- **业务功能概述**: 在 SummaryPanel 追问栏增加「听远程提问」录音识别并自动发送（监听中走 MeetingPipeline 分片 Tap，待机开独立 Loopback 流）；在 HistoryPanel 增加多选框与「合并纪要并提问」/「合并预览」批量工具栏及 MergedSummaryModal；在 TopControlBar 停止监听保存横幅增加「编辑名称」按钮并抽离共用 RenameMeetingModal。
- **核心入口/代码关联**: `frontend/src/components/summary/SummaryPanel.tsx, frontend/src/components/history/HistoryPanel.tsx, frontend/src/components/layout/TopControlBar.tsx, frontend/src/hooks/useMergedAndVoiceQa.ts, src/core/qa_voice_recorder.py, src/api/routes_qa.py`

### 双纪要选择交互与提问回答区自适应撑高
- **实现时间**: 2026-12-08
- **业务功能概述**: HistoryPanel 与 SummaryPanel 为同时具备完整与增量纪要的会议提供独立来源切换，单场追问栏支持逐字稿/完整/增量切换，联合问答提示按真实合并数展示并显示跳过明细；移除 .qa-answer-box 180px 限高，回答内容随流式输出向上撑高至内容区顶部后内部滚动并支持清空。
- **核心入口/代码关联**: `frontend/src/components/history/HistoryPanel.tsx, frontend/src/components/summary/SummaryPanel.tsx, frontend/src/styles/global.css, frontend/src/styles/panels.css, frontend/src/hooks/useMergedAndVoiceQa.ts`

### 追问发送清空输入与问题置顶展示
- **实现时间**: 2026-12-08
- **业务功能概述**: 手动发送提问或语音识别自动发送提问后立即清空底部输入框，useMeetingWorkspace 新增 qaQuestion 状态并在 SummaryPanel 回答区顶部置顶展示本次提问内容与清空操作，滚动条自动复位至顶部。
- **核心入口/代码关联**: `frontend/src/hooks/useMeetingWorkspace.ts, frontend/src/components/summary/SummaryPanel.tsx, frontend/src/App.tsx, frontend/src/styles/global.css`

### 历史记录批量导入会议入口
- **实现时间**: 2026-12-08
- **业务功能概述**: HistoryPanel 右上角新增「导入会议」按钮支持多选 .md/.txt/.json 文件批量导入，导入后自动刷新列表并勾选新导入场次，可直接查看逐字稿/纪要、单场追问、合并提问或重命名。
- **核心入口/代码关联**: `frontend/src/components/history/HistoryPanel.tsx, frontend/src/api/meetingApi.ts, frontend/src/hooks/useMeetingWorkspace.ts, frontend/src/App.tsx`

### 联合问答与 AI 回答区整体收起与展开
- **实现时间**: 2026-12-08
- **业务功能概述**: SummaryPanel 新增 qaCollapsed 局部折叠状态，在跨会议联合问答提示或单场回答框顶部提供收起按钮，将联合问答提示与 AI 回答整体折叠为单行紧凑状态条并保留底部输入框、已合并内容及回答状态，支持点击展开或发送新提问/加载新合并上下文时自动恢复展开。
- **核心入口/代码关联**: `frontend/src/components/summary/SummaryPanel.tsx, frontend/src/styles/global.css`

<!-- FEATURE_LIST_END -->

---

## 4. 关键设计、类与核心接口 (Core Interfaces & Domain Models)

| 分类 (Type) | 符号/类名 (Symbol / Class) | 代码路径 (Code Path) | 职责简述 (Role) |
| :--- | :--- | :--- | :--- |
<!-- SYMBOL_TABLE_START -->
| 前端模块 | `MarkdownRenderer` (`renderMarkdownToHtml`, `markdownToPlainText`) | `frontend/src/utils/markdown.ts` | 零依赖防 XSS 的本地 Markdown 解析与纯文本转换 |
| 前端模块 | `Clipboard & Export` (`copyText`, `copyRichMarkdown`, `downloadMeetingArchive`) | `frontend/src/utils/clipboard.ts` | 剪贴板复制、Blob 下载与导出文件名解析 |
| 状态 Hooks | `useMeetingWorkspace`, `useMergedAndVoiceQa`, `useAppSettings`, `useViewport`, `useSystemTheme` | `frontend/src/hooks/` | 会中/会后状态调度、联合问答与语音提问状态、WS/SSE 实时流、断点和系统主题响应式适配 |
| 组件与服务入口 | `App`, `TopControlBar`, `buildWorkbenchNavItems`, `TranscriptPanel`, `SummaryPanel`, `HistoryPanel`, `SettingsPanel`, `RenameMeetingModal`, `MergedSummaryModal`, `_resolve_static_root` | `frontend/src/App.tsx`, `frontend/src/components/`, `src/api/server.py` | 全屏双栏/单列响应式工作台、保存横幅快捷改名、历史批量导入、多选合并与双纪要来源选择、问答区整体收起/展开、自适应撑高回答框及托管 |
| 语音提问采集 | `QaVoiceRecorder`, `create_qa_router`, `MeetingPipeline.set_chunk_tap` | `src/core/qa_voice_recorder.py`, `src/api/routes_qa.py`, `src/core/meeting_pipeline.py` | 追问栏「听远程提问」按需录音（监听中走只读分片 Tap、待机开独立 Loopback 流）及 ASR 自动识别发送 |
| 音频双通道控制 | `WindowsDualAudioSource.set_channel_enabled`, `DualChannelVadSegmenter.flush_channel`, `MeetingPipeline.set_audio_channels`, `update_audio_channels` | `src/core/audio_capture.py`, `src/core/vad_segmenter.py`, `src/core/meeting_pipeline.py`, `src/api/routes_config.py` | 本地麦克风与远端扬声器 Loopback 独立开关、会中流热启停、VAD 冲刷重置及 `PUT /api/config/audio` + `audio.channels` WS 同步 |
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
- `2026-12-08`: 实现业务功能点【联合问答与 AI 回答区整体收起与展开】。
- `2026-12-08`: 实现业务功能点【历史记录批量导入会议入口】。
- `2026-12-08`: 实现业务功能点【追问发送清空输入与问题置顶展示】。
- `2026-12-08`: 实现业务功能点【双纪要选择交互与提问回答区自适应撑高】。
- `2026-12-08`: 实现业务功能点【远程语音提问自动发送、多选合并问答与保存横幅快捷改名】。
- `2026-12-08`: 实现业务功能点【本地麦克风与远端声音双通道独立开关】。
- `2026-12-08`: 实现业务功能点【LLM API Key 受控按需查看与明文切换】。
- `2026-12-08`: 实现业务功能点【历史记录重命名与安全级联删除】。
- `2026-12-08`: 实现业务功能点【声纹录入通用姓名占位提示规范化】。
- `2026-12-08`: 实现业务功能点【React 19 + Ant Design 6 全屏响应式工作台】。
- `2026-12-08`: 实现业务功能点【产品级设计系统与侧边栏响应式】。
- `2026-12-07`: 实现业务功能点【运行状态真实校验与僵尸会话自愈】。
- `2026-12-07`: 实现业务功能点【CPU 低功耗散热档位与推理线程控制】。
- `2026-12-07`: 实现业务功能点【Markdown 富排版渲染、源码切换与复制导出】。
- `2026-12-07`: 初始化业务模块架构说明文档。
<!-- MODULE_CHANGELOG_END -->
