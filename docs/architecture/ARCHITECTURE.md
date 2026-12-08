# TXHYMeetingSummary 系统架构全景说明书 (System Architecture Blueprint)

> **版本 (Version)**: 1.0.0  
> **更新时间 (Last Updated)**: 2026-12-08  
> **状态 (Status)**: 持续迭代 (Active Living Document)

---

## 1. 系统概述与设计愿景 (System Overview & Vision)
致力于构建高内聚、低耦合、可持续演进的工业级软件系统。

---

## 2. 系统全局分层拓扑 (Global Architecture Topology)

```mermaid
graph TD
    Client["客户端 / 上游调用端 (Client / API Consumer)"]
    Gateway["网关 / 接入层 (API Gateway / Router)"]
    BizModules["核心业务逻辑层 (Business Domain Modules)"]
    SharedCore["通用基建与共享层 (Shared Core / Infrastructure)"]
    DataStore["持久层与外部服务 (Storage / External Services)"]

    Client --> Gateway
    Gateway --> BizModules
    BizModules --> SharedCore
    BizModules --> DataStore
    SharedCore --> DataStore
```

### 2.1 分层架构规范 (Layering Guidelines)
1. **接口/接入层 (Presentation / Controller)**: 仅负责入参校验、协议转换与响应封装，严禁直接嵌入业务逻辑与数据持久化代码。
2. **业务域服务层 (Domain / Service)**: 承载核心业务规则与用例编排，遵循单一职责与高内聚，跨业务域交互必须通过接口/事件解耦。
3. **基础设施与数据层 (Infrastructure / Repository)**: 封装数据库、缓存、网络调用及第三方 API，对外提供抽象接口。
4. **共享与通用层 (Shared / Common)**: 存放无业务状态的工具类、通用常量、基础异常类与模型。

---

## 3. 技术栈与基础组件 (Tech Stack & Core Infrastructure)

| 类别 (Category) | 技术选型 (Technology) | 核心用途 (Purpose) |
| :--- | :--- | :--- |
| **编程语言 / 运行时** | Standard Runtime | 核心开发与运行环境 |
| **开发框架** | Enterprise Framework | 核心服务与依赖注入框架 |
| **持久层 / 数据库** | SQL / NoSQL Database | 业务持久化数据存储 |
| **缓存 / 消息中间件** | Redis / Message Queue | 缓存提速与异步解耦 |

---

## 4. 业务模块索引全景 (Business Modules Matrix)

<!-- MODULE_TABLE_START -->
| 模块名称 (Name) | 职责说明 (Description) | 详细架构文档 (Documentation) | 最后变更 (Last Updated) |
| :--- | :--- | :--- | :--- |
| **前端交互与 Markdown 渲染导出** (`web_ui`) | 提供分角色逐字稿展示、AI 纪要/追问 Markdown 富排版渲染、源码切换、剪贴板复制及完整归档预览与下载。 | [modules/web_ui/README.md](modules/web_ui/README.md) | 2026-12-08 |
| **会议 Markdown 归档与导出** (`meeting_export`) | 生成包含会议元信息、完整/增量纪要及分角色逐字稿的 Markdown 文档，提供安全文件名构造、附件下载与级联删除归档清理。 | [modules/meeting_export/README.md](modules/meeting_export/README.md) | 2026-12-08 |
| **会议实时增量与分段总结** (`meeting_summarizer`) | 提供基于游标过滤、有界上下文与确定性拼接的实时增量纪要生成、分章节深度终版纪要流式输出及会议追问。 | [modules/meeting_summarizer/README.md](modules/meeting_summarizer/README.md) | 2026-12-08 |
<!-- MODULE_TABLE_END -->

---

## 5. 架构决策记录 (Architecture Decision Records, ADR)

<!-- ADR_LIST_START -->
- [暂无决策记录]
<!-- ADR_LIST_END -->

---

## 6. 最近架构与功能变更流 (Recent Feature & Architecture Changes)

<!-- CHANGE_LOG_START -->
- `2026-12-08`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**联合问答与 AI 回答区整体收起与展开**】: SummaryPanel 新增 qaCollapsed 局部折叠状态，在跨会议联合问答提示或单场回答框顶部提供收起按钮，将联合问答提示与 AI 回答整体折叠为单行紧凑状态条并保留底部输入框、已合并内容及回答状态，支持点击展开或发送新提问/加载新合并上下文时自动恢复展开。
- `2026-12-08`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**历史记录批量导入会议入口**】: HistoryPanel 右上角新增「导入会议」按钮支持多选 .md/.txt/.json 文件批量导入，导入后自动刷新列表并勾选新导入场次，可直接查看逐字稿/纪要、单场追问、合并提问或重命名。
- `2026-12-08`: 业务模块 [`meeting_export`](modules/meeting_export/README.md) 新增功能特性【**导出归档一键导入恢复（支持MD/TXT/JSON批量导入）**】: 新增 src/core/meeting_importer.py 与 POST /api/meetings/import，无损解析本系统导出的 .md 归档（含完整纪要、实时增量纪要及游标、分角色逐字稿与多行发言）并兼容通用 Markdown/TXT/JSON，分配独立 meeting_id 写入 SQLite 并归档至 data/exports。
- `2026-12-08`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**追问发送清空输入与问题置顶展示**】: 手动发送提问或语音识别自动发送提问后立即清空底部输入框，useMeetingWorkspace 新增 qaQuestion 状态并在 SummaryPanel 回答区顶部置顶展示本次提问内容与清空操作，滚动条自动复位至顶部。
- `2026-12-08`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**双纪要选择交互与提问回答区自适应撑高**】: HistoryPanel 与 SummaryPanel 为同时具备完整与增量纪要的会议提供独立来源切换，单场追问栏支持逐字稿/完整/增量切换，联合问答提示按真实合并数展示并显示跳过明细；移除 .qa-answer-box 180px 限高，回答内容随流式输出向上撑高至内容区顶部后内部滚动并支持清空。
- `2026-12-08`: 业务模块 [`meeting_summarizer`](modules/meeting_summarizer/README.md) 新增功能特性【**逐字稿自动回退合并与双纪要来源选择**】: 合并问答无纪要但有发言时自动回退纳入原始逐字稿，仅空会议跳过；新增 prefer_incremental 全局策略、逐场 source_overrides 及单场 stream_qa source_kind 选择，让同时拥有完整纪要与增量纪要的会议自由切换提问依据。
- `2026-12-08`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**远程语音提问自动发送、多选合并问答与保存横幅快捷改名**】: 在 SummaryPanel 追问栏增加「听远程提问」录音识别并自动发送（监听中走 MeetingPipeline 分片 Tap，待机开独立 Loopback 流）；在 HistoryPanel 增加多选框与「合并纪要并提问」/「合并预览」批量工具栏及 MergedSummaryModal；在 TopControlBar 停止监听保存横幅增加「编辑名称」按钮并抽离共用 RenameMeetingModal。
- `2026-12-08`: 业务模块 [`meeting_summarizer`](modules/meeting_summarizer/README.md) 新增功能特性【**跨会议多选纪要合并与流式联合问答**】: 支持按勾选顺序合并多场会议纪要（优先选取完整会议纪要，无则自动降级取实时增量纪要，支持上下文预算裁剪与跳过明细），新增 POST /api/meetings/merged/preview 与 POST /api/meetings/merged/qa/stream 实现跨会议出处溯源联合问答。
- `2026-12-08`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**本地麦克风与远端声音双通道独立开关**】: 默认全开 enable_mic 与 enable_loopback，顶栏常驻双通道 Switch 开关与实时电平条，支持待机预设与监听中动态热启停 WASAPI 流、VAD 冲刷重置回声能量，新增 PUT /api/config/audio 与 audio.channels WebSocket 同步，并在未开任何通道时拦截启动会议。
- `2026-12-08`: 业务模块 [`meeting_summarizer`](modules/meeting_summarizer/README.md) 新增功能特性【**纯增量游标纪要生成与有界上下文拼接**】: 重构实时增量纪要为基于 covered_turn_ids 游标的纯增量生成模式：仅以新增发言为主内容，辅以受控字符预算的前序纪要脉络及紧邻衔接滑窗，要求 LLM 仅输出本时段增量纪要并由服务端确定性追加拼接；无新增有效发言时短路返回，兼容旧库迁移与历史无游标纪要。
- `2026-12-08`: 新增业务模块 [**会议实时增量与分段总结** (`meeting_summarizer`)](modules/meeting_summarizer/README.md)。
- `2026-12-08`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**LLM API Key 受控按需查看与明文切换**】: 保持 GET /api/config 默认返回脱敏 api_key_masked，新增 GET /api/config/llm/{profile_name}/key 按需接口；LlmSettingsCard 受控接管 Input.Password 眼睛按钮，点击查看时按需拉取并明文回显真实密钥，支持再次点击隐藏与档位切换重置。
- `2026-12-08`: [`web_ui`](modules/web_ui/README.md) 与 [`meeting_export`](modules/meeting_export/README.md) 新增【**历史记录重命名与安全级联删除**】：前端历史卡片增加名称编辑弹窗与防误删 `Popconfirm`；后端新增 `SqliteStorageRepo.delete_meeting`、`delete_meeting_archive` 及 `DELETE /api/meetings/{meeting_id}`（监听中会话 `409` 拦截，结束会话级联删库并清理本地 `.md` 归档）。
- `2026-12-08`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**声纹录入通用姓名占位提示规范化**】: 移除声纹录入姓名输入框中硬编码的个人示例姓名，统一为通用占位提示「姓名（如：张三）」，同步更新 React 组件、兜底静态页面及 frontend/dist 构建产物。
- `2026-12-08`: [`web_ui`](modules/web_ui/README.md) 架构升级【**React 19 + Ant Design 6 全屏响应式工作台**】：新建 `frontend/`（`react@19.3.1` + `antd@6.7.3` + `vite@8.4.1`），实现桌面 `100vw × 100dvh` 双栏分屏工作台与多列设置栅格、窄屏 375px 单列 4-Tab 响应式折叠，全量以 AntD `Select`/`Segmented`/`Modal` 替代原生下拉控件，并由 `src/api/server.py` 优先托管 `frontend/dist`。
- `2026-12-08`: [`web_ui`](modules/web_ui/README.md) 升级【**产品级设计系统与侧边栏响应式**】：将 `web/styles.css` 拆分为 `web/styles/` 8 层模块化样式（tokens/base/layout/components/overlays/icons/features/markdown），接入腾讯系品牌蓝 Token、暗色模式自适应、对话流逐字稿与 CSS Mask 图标体系，修复 375px 侧边栏横向溢出。
- `2026-12-07`: 修复服务重启后历史记录卡在「监听中」问题并更新 [`web_ui`](modules/web_ui/README.md)【**运行状态真实校验与僵尸会话自愈**】：启动时自动调用 `close_stale_running_meetings` 收口遗留会话并补全归档，API 透出 `is_actually_running` 真值，前端停止/加载严格同步真实运行状态。
- `2026-12-07`: 音频与声纹引擎低功耗优化与 [`web_ui`](modules/web_ui/README.md) 新增【**CPU 低功耗散热档位与推理线程控制**】：默认 `sherpa_num_threads=1`、`chunk_ms=200`、静音零帧跳过重采样、消除重复 Silero VAD 门控、滑窗与声纹采样核心限长至 `3500ms`，并支持界面热切换推理线程数。
- `2026-12-07`: 业务模块 [`meeting_export`](modules/meeting_export/README.md) 新增功能特性【**导出文件名清洗与附件下载头支持**】: 提取 build_export_filename 统一构造安全 .md 文件名，并在 GET /api/meetings/{meeting_id}/export 接口增加可选 download=true 查询参数返回 UTF-8 Content-Disposition 附件头。
- `2026-12-07`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**Markdown 富排版渲染、源码切换与复制导出**】: 为 AI 纪要与追问区域接入零依赖防 XSS Markdown 渲染（支持标题/列表/任务/表格/代码块/时间戳徽章及流式节流渲染），新增渲染/源码视图切换、复制 MD、复制富文本正文、导出当前纪要 .md 及完整归档预览弹窗。
- `2026-12-07`: 新增业务模块 [**会议 Markdown 归档与导出** (`meeting_export`)](modules/meeting_export/README.md)。
- `2026-12-07`: 新增业务模块 [**前端交互与 Markdown 渲染导出** (`web_ui`)](modules/web_ui/README.md)。
- `2026-12-07`: 初始化系统架构全景与业务模块骨架。
<!-- CHANGE_LOG_END -->
