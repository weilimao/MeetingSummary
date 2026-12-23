# 业务模块说明：前端交互与 Markdown 渲染导出 (web_ui)

> **所属业务域**: Web Presentation  
> **维护状态**: 活跃维护 (Active)  
> **最后更新日期**: 2026-12-14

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

### 历史/已结束会议内容展示退出查看
- **实现时间**: 2026-12-08
- **业务功能概述**: useMeetingWorkspace 抽取 resetWorkspaceState 并新增 closeCurrentMeeting（含 SSE 流 AbortController 中止保护与监听态拦截），在 TopControlBar 与 HistoryPanel 当前高亮卡片同步提供「退出查看」按钮，支持一键退出单场会议内容展示恢复空白工作台且不误清跨会议联合问答上下文。
- **核心入口/代码关联**: `frontend/src/hooks/useMeetingWorkspace.ts, frontend/src/components/layout/TopControlBar.tsx, frontend/src/components/history/HistoryPanel.tsx, frontend/src/App.tsx`

### MCP 接入状态与安装使用指南卡片
- **实现时间**: 2026-12-09
- **业务功能概述**: 新增 GET /api/config/mcp 接口动态返回本机 Streamable HTTP URL、Python 解释器路径、项目 cwd 与工具清单；在顶层独立「MCP 使用指南」Tab（窄屏为「MCP」）渲染 McpGuideCard，提供「一键复制给 AI 帮我装 MCP」提示词文案、HTTP 与 Stdio JSON 配置、接入步骤与提问示例，所有复制按钮均具备全局成功气泡提示与 2 秒按钮反馈，同步更新 frontend/dist 构建产物。
- **核心入口/代码关联**: `src/api/routes_config.py, frontend/src/components/settings/McpGuideCard.tsx, frontend/src/components/layout/workbenchNav.tsx, frontend/src/App.tsx, frontend/src/hooks/useAppSettings.ts, frontend/src/api/configApi.ts`

### 独立 MCP 使用指南页签、AI 一键安装文案与复制成功反馈
- **实现时间**: 2026-12-09
- **业务功能概述**: 在 workbenchNav 与 App 新增独立顶层「MCP 使用指南」Tab（窄屏为「MCP」），将 McpGuideCard 从 SettingsPanel 迁出独立展示；在卡片顶部新增「一键复制给 AI 帮我装 MCP」提示词文案区块（含动态 URL、Python 路径、cwd 与工具校验指引），并为卡片内所有复制按钮接入 AntD message.success 全局复制成功气泡与按钮 2 秒态反馈，同步构建 frontend/dist。
- **核心入口/代码关联**: `frontend/src/components/layout/workbenchNav.tsx, frontend/src/App.tsx, frontend/src/components/settings/McpGuideCard.tsx, frontend/src/components/settings/SettingsPanel.tsx, frontend/src/styles/panels.css`

### 通用会议纪要品牌与无平台化文案统一
- **实现时间**: 2026-12-09
- **业务功能概述**: 将页面 title、空白逐字稿引导、默认会议标题（AI 会议纪要）、ASR 热词示例及 McpGuideCard 一键安装 AI 提示文案全面去平台化为「AI 会议笔记（通用会议纪要助手）」与 ai-meeting-summary，保留既有运行环境兼容性。
- **核心入口/代码关联**: `frontend/index.html, frontend/src/components/settings/McpGuideCard.tsx, frontend/src/components/transcript/TranscriptPanel.tsx, frontend/src/hooks/useMeetingWorkspace.ts, frontend/src/components/settings/HardwareAsrCard.tsx, start.bat`

### 增量生成会议纪要开关与停止监听加载反馈
- **实现时间**: 2026-12-09
- **业务功能概述**: 拆分 SummaryHeaderControls 并在「实时增量纪要」旁新增默认开启的「增量生成」Switch（通过 PUT /api/config/summary 持久化）；关闭时禁用手动「实时增量纪要」按钮并更新空状态文案；TopControlBar 在停止监听排空与收尾增量生成期间展示「停止中...」loading 防连点状态，同步重建 frontend/dist。
- **核心入口/代码关联**: `frontend/src/components/summary/SummaryHeaderControls.tsx, frontend/src/components/summary/SummaryPanel.tsx, frontend/src/components/layout/TopControlBar.tsx, frontend/src/hooks/useAppSettings.ts, frontend/src/hooks/useMeetingWorkspace.ts, frontend/src/App.tsx`

### 历史记录界面重构、时间默认命名与 AI 命名实时同步
- **实现时间**: 2026-12-09
- **业务功能概述**: 重构 HistoryPanel 并拆分 HistoryCard：新增关键词搜索、全部/含纪要筛选、选中高亮批量工具栏、按日期分组时间轴（今天/昨天/具体日期）及四段式等高对齐卡片（时长徽章、柔和状态胶囊与单行对齐底栏）；前端默认标题改为 会议 YYYY-MM-DD HH:mm 并监听 `meeting.title_updated` 与 `meeting.auto_naming_finished` 实时刷新顶栏、保存横幅与历史卡片，新增 `autoNamingResolvedRef` 防止停麦后置加载期间的事件竞态覆盖及 5s×10 次详情轮询兜底，同步重建 frontend/dist。
- **核心入口/代码关联**: `frontend/src/components/history/HistoryPanel.tsx, frontend/src/components/history/HistoryCard.tsx, frontend/src/styles/panels.css, frontend/src/utils/format.ts, frontend/src/types/events.ts, frontend/src/hooks/useMeetingWorkspace.ts, frontend/src/components/layout/TopControlBar.tsx`

### 生成完整会议纪要二次确认弹窗防误触
- **实现时间**: 2026-12-09
- **业务功能概述**: 新增 ConfirmGenerateSummaryModal 并接入 SummaryHeaderControls：点击「生成完整纪要」前弹出确认弹窗，展示当前会议主题、逐字稿发言条数（turnCount）与输出篇幅；若已存在完整纪要则提示将覆盖旧内容，取消不发起生成请求，确认后再流式执行 /summarize/stream，同步重建 frontend/dist。
- **核心入口/代码关联**: `frontend/src/components/modals/ConfirmGenerateSummaryModal.tsx, frontend/src/components/summary/SummaryHeaderControls.tsx, frontend/src/components/summary/SummaryPanel.tsx, frontend/src/App.tsx`

### 独立「AI 快速回答」Tab 与远程声音连续监听问答
- **实现时间**: 2026-12-09
- **业务功能概述**: 在 workbenchNav 与 App 新增独立「AI 快速回答」Tab（窄屏为「快速回答」）；新增 QuickAnswerListener 与 /api/quick-answer/{status,start,stop,stream,config}，支持专收远程 Loopback 音频（会议中复用多订阅键 pipeline_tap、待机开独立流）、VAD 自动断句转写推送 quick_answer.transcript，并自动/手动流式生成带外语译文与可复制话术的 AI 快速回答文案（默认通用助手，可选结合当前会议内容）；支持点击「重答」原地清空旧内容/报错并流式覆盖刷新、单卡删除，以及点击标题栏角色标签弹出 QuickAnswerRoleModal 自定义角色定位与背景偏好（写入 config.yaml 的 quick_answer 并通过 build_quick_answer_system_prompt 注入生成），同步更新 frontend/dist。
- **核心入口/代码关联**: `src/core/quick_answer.py, src/api/routes_quick_answer.py, src/shared/config.py, src/core/meeting_pipeline.py, src/api/ws_stream.py, frontend/src/components/quickAnswer/QuickAnswerPanel.tsx, frontend/src/components/modals/QuickAnswerRoleModal.tsx, frontend/src/hooks/useQuickAnswer.ts, frontend/src/hooks/useAppSettings.ts, frontend/src/App.tsx`

### 独显大模型 (GPU) 一键安装向导与独立界面模型下载
- **实现时间**: 2026-12-09
- **业务功能概述**: 新增 src/shared/gpu_installer.py 与根目录 install_gpu.bat，提供 NVIDIA 显卡与 ModelScope 模型缓存检测、一键安装脚本动态导出（GET /api/config/gpu/install-script）及独显大模型后台预下载（POST /api/config/gpu/models/download）；前端新增 GpuSetupModal（顶部直接展示 3 步直给式安装/下载教程与 4 项实时自检）并在切换 GPU 模式缺少依赖时自动引导，在 TopControlBar 与 HardwareAsrCard 支持界面一键下载独显模型与脚本，同步重建 frontend/dist。
- **核心入口/代码关联**: `src/shared/gpu_installer.py, install_gpu.bat, src/api/routes_config.py, src/api/container.py, frontend/src/components/settings/GpuSetupModal.tsx, frontend/src/components/layout/TopControlBar.tsx, frontend/src/components/settings/HardwareAsrCard.tsx, frontend/src/App.tsx`

### 历史记录全选切换与批量删除二次确认弹窗
- **实现时间**: 2026-12-09
- **业务功能概述**: 重构 HistoryPanel 批量选择栏：保留左侧「全选」Checkbox（覆盖含空记录在内的当前列表，支持半选态与二次点击取消全选）并移除冗余的「全选有内容」与「反选」按钮；新增 ConfirmBatchDeleteModal 与「批量删除」入口，删除前弹窗展示待删场次与自动跳过监听中场次提醒，确认后通过 useMeetingWorkspace.deleteMeetings 并发调用 DELETE /api/meetings/{id}、统一刷新列表并清理关联的联合问答上下文，同步重建 frontend/dist。
- **核心入口/代码关联**: `frontend/src/components/history/HistoryPanel.tsx, frontend/src/components/modals/ConfirmBatchDeleteModal.tsx, frontend/src/hooks/useMeetingWorkspace.ts, frontend/src/App.tsx`

### 「API & 声纹库」设置页排版优化
- **实现时间**: 2026-12-10
- **业务功能概述**: 采用铺满工作区宽度的双独立列布局（左列：AI 接口配置 + 团队声纹库；右列：硬件/离线模型/ASR + 数据与模型存储位置），窄屏（<1024px）自动折叠为单列；各卡片统一引入分区标题与虚线分隔、底部操作按钮栏（.settings-card-actions）与反馈提示样式（.settings-feedback）；VoiceprintCard 拆分为多人分离设置、录入新声纹与已注册声纹三分区并改用紧凑空状态；HardwareAsrCard 为离线 ONNX 模型下载按钮补全标签对齐下拉框；设置页样式独立抽离至 settings.css 并同步更新 frontend/dist。
- **核心入口/代码关联**: `frontend/src/components/settings/SettingsPanel.tsx, frontend/src/components/settings/LlmSettingsCard.tsx, frontend/src/components/settings/HardwareAsrCard.tsx, frontend/src/components/settings/VoiceprintCard.tsx, frontend/src/components/settings/StorageLocationCard.tsx, frontend/src/styles/settings.css, frontend/src/styles/panels.css, frontend/src/main.tsx`

### 快速回答快捷浮窗模式
- **实现时间**: 2026-12-10
- **业务功能概述**: 新增 desktopWindowBridge（消费 URL hash 凭据并持久化至 sessionStorage，浏览器无凭据时置灰降级）与 useFloatingMode Hook；在 QuickAnswerPanel 工具栏增加「浮窗模式」切换按钮，拆分共用 QuickAnswerCard 并新增紧凑浮窗视图 QuickAnswerFloatingView（显示「共享屏幕不可见」/「共享隐藏未生效」状态、复用 useQuickAnswer 远程收音与自动回答及最近 2 条识别），接入 App.tsx 浮窗分支与 quickAnswerFloating.css，同步构建 frontend/dist。
- **核心入口/代码关联**: `frontend/src/desktop/desktopConfig.ts, frontend/src/desktop/desktopWindowBridge.ts, frontend/src/hooks/useFloatingMode.ts, frontend/src/components/quickAnswer/QuickAnswerCard.tsx, frontend/src/components/quickAnswer/QuickAnswerFloatingView.tsx, frontend/src/components/quickAnswer/QuickAnswerPanel.tsx, frontend/src/App.tsx, frontend/src/styles/quickAnswerFloating.css`

### 离线 ONNX 与独显大模型实时下载进度展示
- **实现时间**: 2026-12-10
- **业务功能概述**: 新增线程安全 DownloadProgressTracker 追踪模型下载阶段、当前文件名、已下载/总字节数、百分比、EMA 速率与剩余时间；ModelDownloadManager 接入 httpx 分块流式字节采集、镜像回退计数复位与解压状态阶段提示；GpuModelDownloadManager 通过后台轮询线程监控 ModelScope 缓存目录字节增量与阶段切换；/api/config、/api/config/models/status 与 /api/config/gpu/models/status 统一返回 progress 负载；前端 useAppSettings 实现 800ms 实时轮询与页面重进续接，新增 ModelDownloadProgress 组件并接入 TopControlBar、HardwareAsrCard 与 GpuSetupModal，同步构建 frontend/dist。
- **核心入口/代码关联**: `src/shared/download_progress.py, src/shared/model_manager.py, src/shared/gpu_installer.py, src/api/routes_config.py, frontend/src/hooks/useAppSettings.ts, frontend/src/components/settings/ModelDownloadProgress.tsx, frontend/src/components/layout/TopControlBar.tsx, frontend/src/components/settings/HardwareAsrCard.tsx, frontend/src/components/settings/GpuSetupModal.tsx`

### 问答区「单次提问 / 追问模式」多轮上下文对话
- **实现时间**: 2026-12-10
- **业务功能概述**: 从 SummaryPanel 拆分独立 `SummaryQaPanel` 组件并新增 `Segmented` 模式切换（「单次提问」/「追问模式」）；`useMeetingWorkspace` 维护 `qaMode`、`qaTurns` 对话流与请求序列防竞态保护，在追问模式下将历史已完成轮次作为 `history` 随单场或跨会议合并提问流式发送，支持连续追问、展示「提问 / 追问 #N」标签、自动滚动、失败轮次隔离（「未计入上下文」）、一键「新对话」开启新线程，并在切换会议、启停或进出联合问答时自动重置对话状态；同步构建 `frontend/dist`。
- **核心入口/代码关联**: `frontend/src/components/summary/SummaryQaPanel.tsx, frontend/src/components/summary/SummaryPanel.tsx, frontend/src/hooks/useMeetingWorkspace.ts, frontend/src/types/meeting.ts, frontend/src/App.tsx, frontend/src/styles/global.css`

### 「关于」页签、更新日志与版本自动更新交互
- **实现时间**: 2026-12-10
- **业务功能概述**: 新增 src/shared/version.py、src/core/app_update.py、src/adapters/github_release.py 与 src/api/routes_system.py 提供 /api/system/{app-info,release-notes,update/check} 兜底接口；前端抽出 desktopHttp.ts 并新增 desktopUpdateBridge.ts 与 useAppUpdater Hook（启动静默检查、500ms 进度轮询、后台下载、桌面/浏览器双模式兼容）；在 workbenchNav 末位新增「关于」Tab（有新版本显示红点徽标）并新增 AboutPanel、UpdateModal、ReleaseNotesModal 与 about.css，同步构建 frontend/dist。
- **核心入口/代码关联**: `src/shared/version.py, src/core/app_update.py, src/adapters/github_release.py, src/api/routes_system.py, src/api/server.py, frontend/src/desktop/desktopHttp.ts, frontend/src/desktop/desktopUpdateBridge.ts, frontend/src/hooks/useAppUpdater.ts, frontend/src/components/about/, frontend/src/components/layout/workbenchNav.tsx, frontend/src/App.tsx, frontend/src/styles/about.css`

### 声纹库匹配修复、朗读参考文本与音频文件导入声纹
- **实现时间**: 2026-12-11
- **业务功能概述**: 将 SpeakerConfig 与 config.example.yaml 默认 registry_match_threshold 对齐为 0.55 并在 PUT /api/config/speaker 与 VoiceprintCard 开放「声纹库匹配灵敏度」及旧版 0.72 偏高阈值一键修正提醒；新增 SpeechSegment.voiced_samples 携带 Silero 去边缘静音纯人声供 SpeakerManager 提取特征（零额外 VAD 开销）；新增 src/core/audio_loader.py 与 POST /api/config/voiceprints/import（JSON+Base64，soundfile/wave 解码并支持长录音多段均值融合）；VoiceprintCard 新增可切换的 4 组朗读参考文本、4 秒倒计时录制与音频文件导入入口（audioFile.ts 兼容浏览器端 m4a/aac/webm 转 16kHz WAV），同步重建 frontend/dist。
- **核心入口/代码关联**: `config.example.yaml, src/shared/config.py, src/shared/models.py, src/core/audio_loader.py, src/core/speech_gate.py, src/core/speaker_splitter.py, src/core/speaker_manager.py, src/api/routes_config.py, frontend/src/utils/audioFile.ts, frontend/src/api/configApi.ts, frontend/src/hooks/useAppSettings.ts, frontend/src/components/settings/VoiceprintCard.tsx`

### 增量纪要最低条数与触发间隔界面可配置
- **实现时间**: 2026-12-11
- **业务功能概述**: 新增共享表单组件 IncrementalTriggerFields（默认 12 条 / 90 秒），同时接入 SummaryHeaderControls 开关旁快捷设置 Popover（并动态展示 Tooltip 策略）与 LlmSettingsCard 触发策略分区；useAppSettings 新增 updateIncrementalSettings 对接 PUT /api/config/summary 并同步重建 frontend/dist。
- **核心入口/代码关联**: `frontend/src/components/settings/IncrementalTriggerFields.tsx, frontend/src/components/settings/LlmSettingsCard.tsx, frontend/src/components/summary/SummaryHeaderControls.tsx, frontend/src/hooks/useAppSettings.ts, frontend/src/api/configApi.ts, frontend/src/App.tsx`

### start.bat 默认开发热更新启动模式 (npm run dev)
- **实现时间**: 2026-12-11
- **业务功能概述**: 更新根目录 `start.bat`（保持 UTF-8 无 BOM + CRLF）：在检测到 `npm` 与 `frontend\node_modules` 时优先在独立窗口拉起 Vite 开发服务器（`npm run dev -- --strictPort`，固定 `5173` 端口；若 `5173` 已监听则直接复用），待 `5173` 与 `8765` 就绪后打开 `http://localhost:5173/static/` 实现前端源码实时热更新（HMR），主窗口运行 `main.py` 并在退出时清理本次拉起的 `TXHY-Vite-Dev` 伴随进程；缺少 `npm` 或 `frontend\node_modules` 时自动回退至 `http://127.0.0.1:8765` 静态托管模式。
- **核心入口/代码关联**: `start.bat, frontend/vite.config.ts, tests/unit/test_start_bat.py, src/api/server.py`

### 历史记录「告诉 AI」弹窗与按类型复制 MCP 提示词
- **实现时间**: 2026-12-13
- **业务功能概述**: 在 HistoryCard 操作栏新增「告诉 AI」按钮，点击弹出 ShareMeetingMcpModal（「将本次会议通过 MCP 告诉 AI」），提供增量会议纪要、完整会议纪要与逐字稿三个选项；无内容选项自动置灰禁用，点击可用选项通过 copyText 复制对应 ai-meeting-summary MCP 获取提示词（含 get_meeting_summary 与 get_meeting_transcript 分页提示）并附成功反馈与失败手动复制降级，同步重建 frontend/dist。
- **核心入口/代码关联**: `frontend/src/utils/mcpPrompt.ts, frontend/src/components/modals/ShareMeetingMcpModal.tsx, frontend/src/components/history/HistoryCard.tsx, frontend/src/components/history/HistoryPanel.tsx, frontend/src/App.tsx, frontend/src/styles/panels.css`

### macOS 平台能力探测与界面文案适配
- **实现时间**: 2026-12-14
- **业务功能概述**: routes_config._probe_capabilities 新增 platform 与 cuda_supported 字段并在 macOS 下屏蔽 NVIDIA CUDA 模式与 install_gpu.bat 下载；AboutPanel 动态区分 macOS / Windows 桌面客户端标签，QuickAnswerFloatingView 去 Windows 硬编码防截屏文案，HardwareAsrCard 在 macOS 下隐藏 CUDA 独显配置引导，StorageLocationCard 适配 POSIX 示例路径，app_update 与 github.go 支持 .dmg/.zip 资产匹配并重建 frontend/dist。
- **核心入口/代码关联**: `src/api/routes_config.py, src/core/app_update.py, frontend/src/components/about/AboutPanel.tsx, frontend/src/components/quickAnswer/QuickAnswerFloatingView.tsx, frontend/src/components/settings/HardwareAsrCard.tsx, frontend/src/components/settings/StorageLocationCard.tsx`

### AI 模型列表动态获取与虚拟列表搜索选择组件
- **实现时间**: 2026-12-14
- **业务功能概述**: LlmSettingsCard 调换 API Key 与模型名称位置（Base URL + API Key 同行后接模型名称与获取模型按钮）；新增通用 VirtualSearchSelect 组件（固定行高视口切片 + overscan 缓冲，支持直接自定义输入、实时关键词搜索过滤与键盘导航）；后端新增 llm_common.py、OpenAILLMProvider/AnthropicLLMProvider.list_models 与 POST /api/config/llm/models（支持未填 Key 时回退已存密钥，不提前篡改配置），同步重建 frontend/dist。
- **核心入口/代码关联**: `src/adapters/llm_common.py, src/adapters/llm_openai.py, src/adapters/llm_anthropic.py, src/api/routes_config.py, frontend/src/components/common/VirtualSearchSelect.tsx, frontend/src/components/settings/LlmSettingsCard.tsx, frontend/src/api/configApi.ts, frontend/src/hooks/useAppSettings.ts, frontend/src/styles/settings.css`

### 桌面端启动自动检测弹窗与一键下载重启更新
- **实现时间**: 2026-12-14
- **业务功能概述**: useAppUpdater 默认在桌面端启动静默检查发现新版本且未被跳过/未被会议录制抑制时自动弹出 UpdateModal（txhy.updater.skippedVersion 持久化跳过版本），新增 startDownloadAndInstall 与 skipVersion（切后台自动取消自动安装兜底为手动确认）；UpdateModal 提供「跳过此版本」与「立即更新并重启」，下载校验完成后自动调用 bridge.install() 静默升级并重启，同步重建 frontend/dist。
- **核心入口/代码关联**: `frontend/src/hooks/useAppUpdater.ts, frontend/src/components/about/UpdateModal.tsx, frontend/src/components/about/AppUpdateViews.tsx, frontend/src/App.tsx, frontend/src/__tests__/aboutUpdate.test.tsx`

### Windows 耳机切换远端声音自动重绑与双端音频设备选择
- **实现时间**: 2026-12-21
- **业务功能概述**: 新增纯 ctypes Core Audio 双端探测 windows_audio_endpoints.py（eConsole/eCommunications 零新增依赖），精确匹配 Loopback 并支持自动双端仲裁（防重复转写）、PyAudio 重建真刷新与插拔/失活看门狗自动重绑；统一 QuickAnswerListener 与 QaVoiceRecorder 复用 create_audio_source（修复 QaVoiceRecorder 锁外启动防自死锁）；扩展 GET /api/config/audio-devices、PUT /api/config/audio 与 GET /api/config 顶层 audio_device_preferences（保留既有 audio/audio_channels 精确契约）；新增 AudioDeviceFields/AudioDeviceCard 与 TopControlBar 真实缺失状态告警及快捷切换设备 Popover，同步重建 frontend/dist。
- **核心入口/代码关联**: `src/core/windows_audio_endpoints.py, src/core/audio_capture.py, src/core/meeting_pipeline.py, src/core/quick_answer.py, src/core/qa_voice_recorder.py, src/api/routes_config.py, frontend/src/components/settings/AudioDeviceFields.tsx, frontend/src/components/settings/AudioDeviceCard.tsx, frontend/src/components/layout/TopControlBar.tsx`

### 桌面端独显模块界面一键安装管理与切换提示修复
- **实现时间**: 2026-12-21
- **业务功能概述**: 新增 useGpuRuntime 与 GpuManagedRuntimePanel 并接入 GpuSetupModal，桌面安装包态（is_frozen）开放自定义安装目录（含空间/中文路径提示）、国内/官方源切换、一键安装/取消/修复重装/卸载及实时进度与安装日志；源码模式继续保留 install_gpu.bat 向导；修复 HardwareAsrCard 未实际切换时虚假提示「已切换为：独立显卡大模型模式 (FunASR)」的 Bug，并补充 PUT /api/config/asr 与前端 funasr 未安装拦截；同步重建 frontend/dist。
- **核心入口/代码关联**: `frontend/src/hooks/useGpuRuntime.ts, frontend/src/components/settings/GpuManagedRuntimePanel.tsx, frontend/src/components/settings/GpuSetupModal.tsx, frontend/src/components/settings/HardwareAsrCard.tsx, frontend/src/components/settings/SettingsPanel.tsx, frontend/src/App.tsx, frontend/src/types/config.ts, frontend/src/api/configApi.ts`

### 逐字稿原声录音存储开关与单条回放（默认关闭）
- **实现时间**: 2026-12-23
- **业务功能概述**: 新增 TurnAudioStore 与独立路由 routes_audio.py（/api/meetings/{id}/turns/{turn_id}/audio 与 /api/storage/audio{,/cleanup}），复用 soundfile/libsndfile 编码 MP3 CBR（默认 32 kbps / 可选 24 kbps，仅存有效发言不入库 Blob），默认关闭（enable_turn_audio=false）；TranscriptPanel 顶部与 StorageLocationCard 同步提供开关、码率档位、自动保留天数、占用统计与清理入口，并使用单实例 HTMLAudioElement（useTurnAudioPlayer + TurnAudioButton）实现逐条播放、进度条与切换会议停播；同步重建 frontend/dist。
- **核心入口/代码关联**: `src/core/turn_audio_store.py, src/api/routes_audio.py, src/core/meeting_pipeline.py, src/adapters/sqlite_repo.py, frontend/src/hooks/useTurnAudioPlayer.ts, frontend/src/hooks/useTurnAudioStorage.ts, frontend/src/components/transcript/TranscriptPanel.tsx, frontend/src/components/transcript/TurnAudioButton.tsx, frontend/src/components/settings/TurnAudioStorageSection.tsx`

### 追问对话顶部工具栏固定不随内容滚动
- **实现时间**: 2026-12-23
- **业务功能概述**: 将 .qa-answer-box 调整为 Flex 列容器并取消自身滚动，.qa-box-toolbar 设为 flex-shrink: 0 常驻顶部，将滚动容器与 qaBoxRef 迁移至 .qa-turns-list，保证单次/追问多轮对话滚动时标题栏、收起与清空按钮始终固定且滚动条仅作用于内容区；补充局部测试并重建 frontend/dist。
- **核心入口/代码关联**: `frontend/src/styles/global.css, frontend/src/components/summary/SummaryQaPanel.tsx, frontend/src/__tests__/qaFollowup.test.tsx`

<!-- FEATURE_LIST_END -->

---

## 4. 关键设计、类与核心接口 (Core Interfaces & Domain Models)

| 分类 (Type) | 符号/类名 (Symbol / Class) | 代码路径 (Code Path) | 职责简述 (Role) |
| :--- | :--- | :--- | :--- |
<!-- SYMBOL_TABLE_START -->
| 前端模块 | `MarkdownRenderer` (`renderMarkdownToHtml`, `markdownToPlainText`) | `frontend/src/utils/markdown.ts` | 零依赖防 XSS 的本地 Markdown 解析与纯文本转换 |
| 前端模块 | `mcpPrompt` (`getMeetingMcpOptions`, `buildMeetingMcpPrompt`) | `frontend/src/utils/mcpPrompt.ts` | 根据会议状态判定增量纪要/完整纪要/逐字稿可用性并生成对应 `ai-meeting-summary` MCP 工具获取提示词（含长逐字稿分页提示） |
| 前端模块 | `Clipboard & Export` (`copyText`, `copyRichMarkdown`, `downloadMeetingArchive`) | `frontend/src/utils/clipboard.ts` | 剪贴板复制、Blob 下载与导出文件名解析 |
| 前端模块 | `desktopWindowBridge` (`createDesktopWindowBridge`, `resolveDesktopBridgeCredentials`, `consumeDesktopBridgeCredentials`), `desktopUpdateBridge` (`createDesktopUpdateBridge`), `createDesktopRequester` | `frontend/src/desktop/desktopWindowBridge.ts`, `frontend/src/desktop/desktopUpdateBridge.ts`, `frontend/src/desktop/desktopHttp.ts` | 桌面端 URL hash 窗口控制凭据消费与复用、回环 HTTP 公共请求器、`window` 与 `update` 桌面桥接（浏览器下不可用降级） |
| 前端模块 | `Clipboard & Export` (`copyText`, `copyRichMarkdown`, `downloadMeetingArchive`) | `frontend/src/utils/clipboard.ts` | 剪贴板复制、Blob 下载与导出文件名解析 |
| 状态 Hooks | `useMeetingWorkspace` (`closeCurrentMeeting`, `deleteMeetings`, `meeting.title_updated`, `meeting.auto_naming_finished`, `qaMode`, `qaTurns`, `askQuestion`), `useMergedAndVoiceQa`, `useQuickAnswer` (`askQuickAnswer`, `retryQuickAnswer`, `removeCard`), `useFloatingMode`, `useAppSettings` (`refreshAudioDevices`, `updateAudioChannels`), `useAppUpdater` (`startDownloadAndInstall`, `skipVersion`, `suppressAutoPopup`), `useViewport`, `useSystemTheme` | `frontend/src/hooks/` | 会中/会后状态调度、单次/追问多轮对话历史管理、批量删除清理与单次刷新、AI 快速回答远程监听与文案流调度（含原地重答与单卡清理）、桌面浮窗状态同步与切换、音频设备枚举与热切换偏好、应用版本信息与自动更新状态机（启动自动弹窗/跳过版本记忆/一键下载自动静默安装重启/后台下载）、动态时间默认标题与 AI 自动命名 WS 同步（含竞态保护与终态收口兜底）、单场退出复位与 SSE 中止保护、联合问答与语音提问状态、断点和系统主题响应式适配 |
| 组件与服务入口 | `App`, `TopControlBar`, `buildWorkbenchNavItems`, `TranscriptPanel`, `SummaryPanel`, `SummaryQaPanel`, `SummaryHeaderControls`, `ConfirmGenerateSummaryModal`, `QuickAnswerPanel`, `QuickAnswerCard`, `QuickAnswerFloatingView`, `QuickAnswerRoleModal`, `HistoryPanel`, `HistoryCard`, `ShareMeetingMcpModal`, `ConfirmBatchDeleteModal`, `SettingsPanel`, `LlmSettingsCard`, `VirtualSearchSelect`, `IncrementalTriggerFields`, `VoiceprintCard`, `AudioDeviceCard`, `AudioDeviceFields`, `StorageLocationCard`, `HardwareAsrCard`, `ModelDownloadProgress`, `GpuSetupModal`, `McpGuideCard`, `AboutView`, `AboutPanel`, `UpdateModal`, `ReleaseNotesModal`, `AppUpdateDialogs`, `RenameMeetingModal`, `MergedSummaryModal`, `_resolve_static_root` | `frontend/src/App.tsx`, `frontend/src/components/`, `src/api/server.py` | 全屏双栏/单列响应式工作台、纪要面板多轮追问（单次/追问模式切换与多轮渲染）、「AI 快速回答」独立页签、桌面快捷浮窗视图与角色定位设置、AI 接口虚拟列表模型选择器与动态获取、实时增量触发条件配置（工作台快捷弹窗与设置页复用）、音频采集与耳机设备选择卡片及顶栏快捷 Popover、自定义数据与模型存储位置及迁移设置、独显 GPU 安装向导与模型下载实时进度展示、生成完整纪要与历史批量删除二次确认弹窗、「关于」页签与版本更新/日志弹窗、日期分组与等高历史卡片布局、全选切换与批量删除、关键词搜索与含纪要筛选、增量生成开关与停止中反馈、历史批量导入、多选合并与 MCP 指南托管 |
| 模型列表拉取 | `normalize_models_endpoint`, `extract_model_ids`, `OpenAILLMProvider.list_models`, `AnthropicLLMProvider.list_models`, `fetch_llm_models`, `configApi.fetchLlmModels` | `src/adapters/llm_common.py`, `src/adapters/llm_openai.py`, `src/adapters/llm_anthropic.py`, `src/api/routes_config.py`, `frontend/src/api/configApi.ts`, `frontend/src/hooks/useAppSettings.ts` | 规范化 OpenAI / Anthropic `/models` 端点（含 404 回退与分页/去重），提供 `POST /api/config/llm/models` 支持基于当前 Base URL 与 Key（留空回退已存密钥）动态拉取可用模型列表 |
| 后端版本与系统接口 | `get_app_version`, `build_app_info`, `load_release_notes`, `AppUpdateChecker`, `GitHubReleaseSource`, `create_system_router` | `src/shared/version.py`, `src/core/app_update.py`, `src/adapters/github_release.py`, `src/api/routes_system.py` | 读取注入版本号与 `release-notes.md`、提供 `/api/system/{app-info,release-notes,update/check}` 供浏览器及调试模式查看版本与检查更新 |
| 独显安装与模型管理 | `DownloadProgressTracker`, `ModelDownloadManager`, `probe_nvidia_hardware`, `inspect_gpu_models`, `build_gpu_install_script`, `GpuModelDownloadManager`, `GpuRuntimeInstaller`, `GpuManagedRuntimePanel`, `useGpuRuntime`, `download_gpu_install_script`, `download_models`, `download_gpu_models`, `_probe_capabilities (is_frozen, gpu_runtime_mode)` | `src/shared/download_progress.py`, `src/shared/model_manager.py`, `src/shared/gpu_installer.py`, `src/shared/gpu_runtime_installer.py`, `src/api/routes_gpu_runtime.py`, `src/api/routes_config.py`, `src/api/container.py`, `frontend/src/hooks/useGpuRuntime.ts`, `frontend/src/components/settings/GpuManagedRuntimePanel.tsx`, `install_gpu.bat` | 线程安全模型下载进度追踪、离线 ONNX 流式分块下载、ModelScope 缓存增量监控、NVIDIA 硬件显卡探测、桌面端外置 GPU 运行模块一键安装/取消/卸载管理界面与源码模式一键批处理脚本（含 `PUT /api/config/asr` 与切换反馈误导拦截） |
| 语音提问采集 | `QaVoiceRecorder` (`audio_config`, `_create_and_start_standalone_source`), `create_qa_router`, `MeetingPipeline.add_chunk_tap` / `set_chunk_tap` | `src/core/qa_voice_recorder.py`, `src/api/routes_qa.py`, `src/core/meeting_pipeline.py` | 追问栏「听远程提问」按需录音（监听中走多订阅键只读分片 Tap、待机统一复用 `create_audio_source` 与用户设备偏好，锁外启动避免回调自死锁）及 ASR 自动识别发送 |
| AI 快速回答监听 | `QuickAnswerListener` (`_on_standalone_devices_changed`), `build_quick_answer_system_prompt`, `stream_quick_answer`, `create_quick_answer_router` | `src/core/quick_answer.py`, `src/api/routes_quick_answer.py`, `src/api/ws_stream.py` | 「AI 快速回答」独立远程扬声器连续监听（Tap/独立 Loopback 流，支持耳机插拔 `quick_answer.status` 推送）、VAD 自动断句、外语译文+话术流式回答、自定义角色定位持久化注入及可选会议上下文关联 |
| 音频双通道控制与耳机热切换 | `get_windows_default_endpoints`, `match_wasapi_loopback`, `resolve_loopback_targets`, `resolve_mic_target`, `create_audio_source`, `list_audio_devices`, `WindowsDualAudioSource` (`reload_devices`, `_watchdog_loop`, `_should_emit_loopback_chunk`), `MacOSDualAudioSource`, `DualChannelVadSegmenter.flush_channel`, `MeetingPipeline.set_audio_channels`, `update_audio_channels`, `get_audio_devices` | `src/core/windows_audio_endpoints.py`, `src/core/audio_capture.py`, `src/core/audio_capture_mac.py`, `src/core/vad_segmenter.py`, `src/core/meeting_pipeline.py`, `src/api/routes_config.py` | 纯 `ctypes` Core Audio `eConsole`/`eCommunications` 双端探测、精确 Loopback 匹配、自动双端仲裁（防重复转写）、`PyAudio` 重建真刷新与插拔/失活看门狗自动重绑、设备偏好 `GET/PUT /api/config/audio(-devices)`（保留既有 `audio`/`audio_channels` 精确契约）及顶栏真实缺失告警 |
| 声纹录入、导入与匹配 | `decode_audio_bytes`, `prepareVoiceprintAudioPayload`, `SileroSpeechGate.split_speech_regions_with_bounds`, `SpeakerChangeSplitter`, `SpeakerManager`, `import_voiceprint`, `VoiceprintCard` (`VOICEPRINT_READING_SCRIPTS`) | `src/core/audio_loader.py`, `src/core/speech_gate.py`, `src/core/speaker_splitter.py`, `src/core/speaker_manager.py`, `src/api/routes_config.py`, `frontend/src/utils/audioFile.ts`, `frontend/src/components/settings/VoiceprintCard.tsx` | 声纹库匹配阈值统一 (`0.55`) 与界面联动告警、去静音纯人声 `voiced_samples` 对齐、朗读参考文案与 4s 录制倒计时、以及本地音频文件解码重采样导入多样本融合 |
| 逐字稿原声录音与单条回放 | `TurnAudioStore`, `create_audio_router`, `useTurnAudioStorage`, `useTurnAudioPlayer`, `TurnAudioButton`, `TurnAudioStorageSection` | `src/core/turn_audio_store.py`, `src/api/routes_audio.py`, `frontend/src/hooks/useTurnAudioStorage.ts`, `frontend/src/hooks/useTurnAudioPlayer.ts`, `frontend/src/components/transcript/TurnAudioButton.tsx`, `frontend/src/components/settings/TurnAudioStorageSection.tsx` | 默认关闭（`enable_turn_audio=false`）的按条 MP3 CBR 原声存储（`32/24 kbps`）、防穿越 `Range` 流式播放、单实例 `<audio>` 互斥播控、占用统计及保留天数/一键清理 |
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
- `2026-12-23`: 实现业务功能点【追问对话顶部工具栏固定不随内容滚动】。
- `2026-12-23`: 实现业务功能点【逐字稿原声录音存储开关与单条回放（默认关闭）】。
- `2026-12-21`: 实现业务功能点【桌面端独显模块界面一键安装管理与切换提示修复】。
- `2026-12-21`: 实现业务功能点【Windows 耳机切换远端声音自动重绑与双端音频设备选择】。
- `2026-12-14`: 实现业务功能点【桌面端启动自动检测弹窗与一键下载重启更新】。
- `2026-12-14`: 实现业务功能点【AI 模型列表动态获取与虚拟列表搜索选择组件】。
- `2026-12-14`: 实现业务功能点【macOS 平台能力探测与界面文案适配】。
- `2026-12-13`: 实现业务功能点【历史记录「告诉 AI」弹窗与按类型复制 MCP 提示词】。
- `2026-12-11`: 实现业务功能点【start.bat 默认开发热更新启动模式 (npm run dev)】。
- `2026-12-11`: 实现业务功能点【增量纪要最低条数与触发间隔界面可配置】。
- `2026-12-11`: 实现业务功能点【声纹库匹配修复、朗读参考文本与音频文件导入声纹】。
- `2026-12-10`: 实现业务功能点【「关于」页签、更新日志与版本自动更新交互】。
- `2026-12-10`: 实现业务功能点【问答区「单次提问 / 追问模式」多轮上下文对话】。
- `2026-12-10`: 实现业务功能点【离线 ONNX 与独显大模型实时下载进度展示】。
- `2026-12-10`: 实现业务功能点【快速回答快捷浮窗模式】。
- `2026-12-10`: 实现业务功能点【「API & 声纹库」设置页排版优化】。
- `2026-12-09`: 实现业务功能点【历史记录全选反选切换与批量删除二次确认弹窗】。
- `2026-12-09`: 实现业务功能点【独显大模型 (GPU) 一键安装向导与独立界面模型下载】。
- `2026-12-09`: 实现业务功能点【独立「AI 快速回答」Tab 与远程声音连续监听问答】。
- `2026-12-09`: 实现业务功能点【生成完整会议纪要二次确认弹窗防误触】。
- `2026-12-09`: 实现业务功能点【历史记录界面重构、时间默认命名与 AI 命名实时同步】。
- `2026-12-09`: 实现业务功能点【增量生成会议纪要开关与停止监听加载反馈】。
- `2026-12-09`: 实现业务功能点【通用会议纪要品牌与无平台化文案统一】。
- `2026-12-09`: 实现业务功能点【独立 MCP 使用指南页签、AI 一键安装文案与复制成功反馈】。
- `2026-12-09`: 实现业务功能点【MCP 接入状态与安装使用指南卡片】。
- `2026-12-08`: 实现业务功能点【历史/已结束会议内容展示退出查看】。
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
