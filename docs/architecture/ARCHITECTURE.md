# TXHYMeetingSummary 系统架构全景说明书 (System Architecture Blueprint)

> **版本 (Version)**: 1.0.0  
> **更新时间 (Last Updated)**: 2026-12-11  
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
| **前端交互与 Markdown 渲染导出** (`web_ui`) | 提供分角色逐字稿展示、AI 纪要/追问 Markdown 富排版渲染、源码切换、剪贴板复制及完整归档预览与下载。 | [modules/web_ui/README.md](modules/web_ui/README.md) | 2026-12-11 |
| **会议 Markdown 归档与导出** (`meeting_export`) | 生成包含会议元信息、完整/增量纪要及分角色逐字稿的 Markdown 文档，提供安全文件名构造、附件下载与级联删除归档清理。 | [modules/meeting_export/README.md](modules/meeting_export/README.md) | 2026-12-08 |
| **会议实时增量与分段总结** (`meeting_summarizer`) | 提供基于游标过滤、有界上下文与确定性拼接的实时增量纪要生成、分章节深度终版纪要流式输出及会议追问。 | [modules/meeting_summarizer/README.md](modules/meeting_summarizer/README.md) | 2026-12-10 |
| **MCP 外部 AI 接入服务** (`meeting_mcp`) | 提供零依赖 JSON-RPC 2.0 MCP 协议核心、Streamable HTTP (/mcp) 与独立 Stdio 命令行入口，供外部 AI 客户端读取或触发完整/增量会议纪要及逐字稿。 | [modules/meeting_mcp/README.md](modules/meeting_mcp/README.md) | 2026-12-09 |
| **Windows 桌面端与安装包构建** (`desktop_packaging`) | 基于 Wails v2 (Go) 桌面壳、PyInstaller 后端 Sidecar 与 NSIS 安装包提供原生桌面窗口、系统托盘、单实例唤醒、用户数据路径隔离及按需模型下载能力。 | [modules/desktop_packaging/README.md](modules/desktop_packaging/README.md) | 2026-12-10 |
<!-- MODULE_TABLE_END -->

---

## 5. 架构决策记录 (Architecture Decision Records, ADR)

<!-- ADR_LIST_START -->
- [暂无决策记录]
<!-- ADR_LIST_END -->

---

## 6. 最近架构与功能变更流 (Recent Feature & Architecture Changes)

<!-- CHANGE_LOG_START -->
- `2026-12-23`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**追问对话顶部工具栏固定不随内容滚动**】: 将 .qa-answer-box 调整为 Flex 列容器并取消自身滚动，.qa-box-toolbar 设为 flex-shrink: 0 常驻顶部，将滚动容器与 qaBoxRef 迁移至 .qa-turns-list，保证单次/追问多轮对话滚动时标题栏、收起与清空按钮始终固定且滚动条仅作用于内容区；补充局部测试并重建 frontend/dist。
- `2026-12-23`: 业务模块 [`desktop_packaging`](modules/desktop_packaging/README.md) 新增功能特性【**storage.audio_dir 路径隔离与目录迁移适配**】: StorageConfig 新增 audio_dir/enable_turn_audio/audio_bitrate_preset/audio_retention_days（默认关闭），并在 normalize_config_paths、save_config 与 storage_migrator._rewrite_migrated_config 中补齐 audio_dir 相对路径解析与归一化；零新增第三方依赖，PyInstaller _soundfile_data 原生兼容 Windows/macOS。
- `2026-12-23`: 业务模块 [`meeting_export`](modules/meeting_export/README.md) 新增功能特性【**删除会议级联清理逐字稿录音目录**】: routes_meeting.delete_meeting 在清理 SQLite 级联记录与 data/exports/*.md 归档后同步调用 TurnAudioStore.delete_meeting_audio 释放 data/audio/{meeting_id}/ 磁盘空间并返回 deleted_audio_files；监听中会议仍受 409 拦截保护；Markdown 导出格式不变。
- `2026-12-23`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**逐字稿原声录音存储开关与单条回放（默认关闭）**】: 新增 TurnAudioStore 与独立路由 routes_audio.py（/api/meetings/{id}/turns/{turn_id}/audio 与 /api/storage/audio{,/cleanup}），复用 soundfile/libsndfile 编码 MP3 CBR（默认 32 kbps / 可选 24 kbps，仅存有效发言不入库 Blob），默认关闭（enable_turn_audio=false）；TranscriptPanel 顶部与 StorageLocationCard 同步提供开关、码率档位、自动保留天数、占用统计与清理入口，并使用单实例 HTMLAudioElement（useTurnAudioPlayer + TurnAudioButton）实现逐条播放、进度条与切换会议停播；同步重建 frontend/dist。
- `2026-12-21`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**桌面端独显模块界面一键安装管理与切换提示修复**】: 新增 useGpuRuntime 与 GpuManagedRuntimePanel 并接入 GpuSetupModal，桌面安装包态（is_frozen）开放自定义安装目录（含空间/中文路径提示）、国内/官方源切换、一键安装/取消/修复重装/卸载及实时进度与安装日志；源码模式继续保留 install_gpu.bat 向导；修复 HardwareAsrCard 未实际切换时虚假提示「已切换为：独立显卡大模型模式 (FunASR)」的 Bug，并补充 PUT /api/config/asr 与前端 funasr 未安装拦截；同步重建 frontend/dist。
- `2026-12-21`: 业务模块 [`desktop_packaging`](modules/desktop_packaging/README.md) 新增功能特性【**桌面端按需独立下载安装 GPU 运行模块与子进程 IPC**】: 保持主安装包轻量化，新增外置受管 GPU 运行时（gpu_runtime_paths / gpu_worker_script / gpu_runtime_bootstrap / gpu_runtime_installer）支持在用户可写目录免 Admin/免 Conda 一键下载便携 Python 3.12 Embeddable、PyTorch cu128（含 RTX 50 系列 sm_120 内核冒烟校验）、FunASR 与 ModelScope 及可选大模型权重，支持国内/官方多镜像回退、实时进度、取消与标记文件防误删卸载；新增 gpu_worker_client（RemoteFunASREngine / RemoteCamPlusPlusEngine）经 127.0.0.1 随机端口与 X-Worker-Token 通信并随 JobObject/shutdown 自动释放显存；routes_gpu_runtime 暴露 /api/config/gpu/runtime/*。
- `2026-12-21`: 业务模块 [`desktop_packaging`](modules/desktop_packaging/README.md) 新增功能特性【**v0.2.2 版本元数据对齐与发布日志**】: 在 release-notes.md 顶部新增 ### v0.2.2 更新日志（Windows 耳机切换远端声音自动重绑、双端仲裁及音频设备选择与真实状态告警），同步更新 src/shared/version.py DEFAULT_APP_VERSION、desktop/wails.json productVersion、pyproject.toml version 与 frontend/package.json version 为 0.2.2，并通过 extract_release_notes.ps1 预检验证 GitHub Release 正文提取。
- `2026-12-21`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**Windows 耳机切换远端声音自动重绑与双端音频设备选择**】: 新增纯 ctypes Core Audio 双端探测 windows_audio_endpoints.py（eConsole/eCommunications 零新增依赖），精确匹配 Loopback 并支持自动双端仲裁（防重复转写）、PyAudio 重建真刷新与插拔/失活看门狗自动重绑；统一 QuickAnswerListener 与 QaVoiceRecorder 复用 create_audio_source（修复 QaVoiceRecorder 锁外启动防自死锁）；扩展 GET /api/config/audio-devices、PUT /api/config/audio 与 GET /api/config 顶层 audio_device_preferences（保留既有 audio/audio_channels 精确契约）；新增 AudioDeviceFields/AudioDeviceCard 与 TopControlBar 真实缺失状态告警及快捷切换设备 Popover，同步重建 frontend/dist。
- `2026-12-14`: 业务模块 [`desktop_packaging`](modules/desktop_packaging/README.md) 新增功能特性【**v0.2.1 版本元数据对齐与发布日志**】: 在 release-notes.md 顶部新增 ### v0.2.1 更新日志（桌面端启动自动更新弹窗与一键下载重启升级），同步更新 src/shared/version.py DEFAULT_APP_VERSION、desktop/wails.json productVersion、pyproject.toml version 与 frontend/package.json version 为 0.2.1，并通过 extract_release_notes.ps1 预检验证 GitHub Release 正文提取。
- `2026-12-14`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**桌面端启动自动检测弹窗与一键下载重启更新**】: useAppUpdater 默认在桌面端启动静默检查发现新版本且未被跳过/未被会议录制抑制时自动弹出 UpdateModal（txhy.updater.skippedVersion 持久化跳过版本），新增 startDownloadAndInstall 与 skipVersion（切后台自动取消自动安装兜底为手动确认）；UpdateModal 提供「跳过此版本」与「立即更新并重启」，下载校验完成后自动调用 bridge.install() 静默升级并重启，同步重建 frontend/dist。
- `2026-12-14`: 业务模块 [`desktop_packaging`](modules/desktop_packaging/README.md) 新增功能特性【**v0.2.0 版本元数据对齐与发布日志**】: 在 release-notes.md 顶部新增 ### v0.2.0 更新日志（macOS 桌面端、历史记录「告诉 AI」MCP 弹窗、模型列表动态获取与虚拟列表选择组件），同步更新 src/shared/version.py DEFAULT_APP_VERSION、desktop/wails.json productVersion 与 pyproject.toml version 为 0.2.0，并通过 extract_release_notes.ps1 预检验证 GitHub Release 正文提取。
- `2026-12-14`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**AI 模型列表动态获取与虚拟列表搜索选择组件**】: LlmSettingsCard 调换 API Key 与模型名称位置（Base URL + API Key 同行后接模型名称与获取模型按钮）；新增通用 VirtualSearchSelect 组件（固定行高视口切片 + overscan 缓冲，支持直接自定义输入、实时关键词搜索过滤与键盘导航）；后端新增 llm_common.py、OpenAILLMProvider/AnthropicLLMProvider.list_models 与 POST /api/config/llm/models（支持未填 Key 时回退已存密钥，不提前篡改配置），同步重建 frontend/dist。
- `2026-12-14`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**macOS 平台能力探测与界面文案适配**】: routes_config._probe_capabilities 新增 platform 与 cuda_supported 字段并在 macOS 下屏蔽 NVIDIA CUDA 模式与 install_gpu.bat 下载；AboutPanel 动态区分 macOS / Windows 桌面客户端标签，QuickAnswerFloatingView 去 Windows 硬编码防截屏文案，HardwareAsrCard 在 macOS 下隐藏 CUDA 独显配置引导，StorageLocationCard 适配 POSIX 示例路径，app_update 与 github.go 支持 .dmg/.zip 资产匹配并重建 frontend/dist。
- `2026-12-14`: 业务模块 [`desktop_packaging`](modules/desktop_packaging/README.md) 新增功能特性【**macOS 跨平台桌面端与双通道音频兼容**】: 抽象 create_audio_source / list_audio_devices 跨平台音频采集工厂并新增 MacOSDualAudioSource（支持 macOS 14.2+ CoreAudio Process Tap 原生内录助手与 sounddevice + BlackHole 虚拟声卡双模采集）；paths.py 与 app.go 适配 ~/Library/Application Support 路径隔离与 Finder 目录打开；routes_config.py 新增 osascript 目录选择并隔离 CUDA 独显安装接口；desktop/ 补齐 Darwin 单实例 flock、菜单栏托盘、进程组清理、.app/Contents/Resources/backend 探测、CGo NSWindowSharingNone 防截屏及 Info.plist/entitlements.plist；新增 scripts/build_macos.sh、scripts/macos/txhy_audio_tap.swift 与 .github/workflows/build.yml macos-latest 自动打包发布任务。
- `2026-12-13`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**历史记录「告诉 AI」弹窗与按类型复制 MCP 提示词**】: 在 HistoryCard 操作栏新增「告诉 AI」按钮，点击弹出 ShareMeetingMcpModal（「将本次会议通过 MCP 告诉 AI」），提供增量会议纪要、完整会议纪要与逐字稿三个选项；无内容选项自动置灰禁用，点击可用选项通过 copyText 复制对应 ai-meeting-summary MCP 获取提示词（含 get_meeting_summary 与 get_meeting_transcript 分页提示）并附成功反馈与失败手动复制降级，同步重建 frontend/dist。
- `2026-12-11`: 业务模块 [`desktop_packaging`](modules/desktop_packaging/README.md) 新增功能特性【**安装与静默更新自动定位历史安装目录**】: 修复 `build/installer.nsi` 在 `.onInit` 先执行 `SetRegView 64` 后从 64 位（及 32 位兼容）HKLM 卸载注册表读取 `InstallLocation`/`UninstallString` 回填 `$INSTDIR` 并尊重命令行 `/D=`，在静默升级重启前重置 `SetOutPath "$INSTDIR"`；`desktop/internal/update/installer_windows.go` 新增 `resolveInstallArgs` 在检测到同级 `uninstall.exe` 时自动附带 `/S /D=<当前安装目录>`，确保手动覆写安装与应用内更新重启均落盘并启动于原选择目录；补充 Go/Python 单元测试。
- `2026-12-11`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**start.bat 默认开发热更新启动模式 (npm run dev)**】: 更新 `start.bat` 在检测到 `npm` 与 `frontend\node_modules` 时优先复用或拉起独立 Vite HMR 进程（`npm run dev -- --strictPort`，端口 `5173`），等待 `5173` 与 `8765` 就绪后打开 `http://localhost:5173/static/` 并在主窗口运行 `main.py`（退出时清理本次拉起的 `TXHY-Vite-Dev` 进程）；无前端开发依赖时自动回退至 `http://127.0.0.1:8765` 静态托管模式，同步更新 `tests/unit/test_start_bat.py`。
- `2026-12-11`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**增量纪要最低条数与触发间隔界面可配置**】: 新增共享表单组件 IncrementalTriggerFields（默认 12 条 / 90 秒），同时接入 SummaryHeaderControls 开关旁快捷设置 Popover（并动态展示 Tooltip 策略）与 LlmSettingsCard 触发策略分区；useAppSettings 新增 updateIncrementalSettings 对接 PUT /api/config/summary 并同步重建 frontend/dist。
- `2026-12-11`: 业务模块 [`meeting_summarizer`](modules/meeting_summarizer/README.md) 新增功能特性【**实时增量纪要最低条数默认 12 条与触发参数热更新**】: 将 LLMConfig.summary_min_new_turns 默认值调整为 12（与 summary_interval_seconds 默认 90 秒配套），修改 MeetingPipeline._auto_summary_loop 在每轮检测中动态读取条数与间隔阈值以支持会中热生效；GET /api/config 补全返回 summary_min_new_turns，PUT /api/config/summary 新增 summary_interval_seconds(15~3600) 与 summary_min_new_turns(1~200) 校验及持久化。
- `2026-12-11`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**声纹库匹配修复、朗读参考文本与音频文件导入声纹**】: 将 SpeakerConfig 与 config.example.yaml 默认 registry_match_threshold 对齐为 0.55 并在 PUT /api/config/speaker 与 VoiceprintCard 开放「声纹库匹配灵敏度」及旧版 0.72 偏高阈值一键修正提醒；新增 SpeechSegment.voiced_samples 携带 Silero 去边缘静音纯人声供 SpeakerManager 提取特征（零额外 VAD 开销）；新增 src/core/audio_loader.py 与 POST /api/config/voiceprints/import（JSON+Base64，soundfile/wave 解码并支持长录音多段均值融合）；VoiceprintCard 新增可切换的 4 组朗读参考文本、4 秒倒计时录制与音频文件导入入口（audioFile.ts 兼容浏览器端 m4a/aac/webm 转 16kHz WAV），同步重建 frontend/dist。
- `2026-12-11`: 业务模块 [`meeting_summarizer`](modules/meeting_summarizer/README.md) 新增功能特性【**会后 AI 自动命名 WebSocket 实时广播与终态收口修复**】: 在 ws_stream.STREAM_TOPICS 补全 meeting.title_updated 与 meeting.auto_naming_finished 订阅转发；routes_meeting._auto_name_meeting_after_stop 增加 45s 超时保护与 finally 终态收口广播，update_meeting_title 同步广播 manual 标题更新；前端 useMeetingWorkspace 处理 meeting.auto_naming_finished、增加 autoNamingResolvedRef 消除停麦后置加载竞态并添加 5s×10 次详情轮询兜底，同步重建 frontend/dist。
- `2026-12-10`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**「关于」页签、更新日志与版本自动更新交互**】: 新增 src/shared/version.py、src/core/app_update.py、src/adapters/github_release.py 与 src/api/routes_system.py 提供 /api/system/{app-info,release-notes,update/check} 兜底接口；前端抽出 desktopHttp.ts 并新增 desktopUpdateBridge.ts 与 useAppUpdater Hook（启动静默检查、500ms 进度轮询、后台下载、桌面/浏览器双模式兼容）；在 workbenchNav 末位新增「关于」Tab（有新版本显示红点徽标）并新增 AboutPanel、UpdateModal、ReleaseNotesModal 与 about.css，同步构建 frontend/dist。
- `2026-12-10`: 业务模块 [`desktop_packaging`](modules/desktop_packaging/README.md) 新增功能特性【**GitHub Actions 自动发布与桌面端应用内静默更新**】: 修正 .gitignore 跟踪 build/txhy-server.spec 与 build/installer.nsi，新增 .github/workflows/build.yml、release-notes.md 与 scripts/extract_release_notes.ps1 支持 v* Tag 自动构建 Windows 安装包并发布 GitHub Release；新增 desktop/version.go 与 desktop/internal/update 包（系统代理、语义版本对比、%LOCALAPPDATA% 缓存与 SHA256 校验、ShellExecuteW runas /S 静默安装），通过 windowctl.Server.Mount 暴露受 X-Desktop-Token 保护的 /api/app/info、/api/app/open-url 与 /api/update/* 接口；installer.nsi 增加锁等待、清理旧 backend 与静默升级自启逻辑，sidecar 向后端注入 TXHY_APP_VERSION。
- `2026-12-10`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**问答区「单次提问 / 追问模式」多轮上下文对话**】: 从 SummaryPanel 拆分独立 SummaryQaPanel 并提供「单次提问 / 追问模式」切换；useMeetingWorkspace 维护多轮 qaTurns 与请求序号防竞态保护，在追问模式下自动附带前序已完成问答轮次发起单场或跨会议合并追问，展示「提问 / 追问 #N」气泡流与「新对话」清空入口，并在切换会议、开麦重开或切换联合问答时自动隔离重置，同步构建 frontend/dist。
- `2026-12-10`: 业务模块 [`meeting_summarizer`](modules/meeting_summarizer/README.md) 新增功能特性【**多轮上下文追问模式（单场与跨会议合并）**】: 新增 src/core/qa_history.py 与 src/api/qa_schemas.py，为 /api/meetings/{id}/qa/stream 与 /api/meetings/merged/qa/stream 增加 history 多轮上下文支持（白名单过滤 role、去悬空轮次、最多 8 轮 / 12,000 字符裁剪，并将最新会议内容注入首轮 user 消息）；OpenAILLMProvider 与 AnthropicLLMProvider 新增原生多轮 stream_chat 并在 stream_llm_chat 中向下兼容 stream_complete。
- `2026-12-10`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**离线 ONNX 与独显大模型实时下载进度展示**】: 新增线程安全 DownloadProgressTracker 追踪模型下载阶段、当前文件名、已下载/总字节数、百分比、EMA 速率与剩余时间；ModelDownloadManager 接入 httpx 分块流式字节采集、镜像回退计数复位与解压状态阶段提示；GpuModelDownloadManager 通过后台轮询线程监控 ModelScope 缓存目录字节增量与阶段切换；/api/config、/api/config/models/status 与 /api/config/gpu/models/status 统一返回 progress 负载；前端 useAppSettings 实现 800ms 实时轮询与页面重进续接，新增 ModelDownloadProgress 组件并接入 TopControlBar、HardwareAsrCard 与 GpuSetupModal，同步构建 frontend/dist。
- `2026-12-10`: 业务模块 [`desktop_packaging`](modules/desktop_packaging/README.md) 新增功能特性【**双击打包入口 build_desktop.bat**】: 在项目根目录新增 UTF-8 无 BOM + CRLF 的 Windows 批处理脚本 `build_desktop.bat`，自动补充 `%USERPROFILE%\go\bin` 到 PATH 并透传参数调用 `scripts/build_desktop.ps1`，支持双击一键构建完整 Windows 安装包并显示结果。
- `2026-12-10`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**快速回答快捷浮窗模式**】: 新增 desktopWindowBridge（消费 URL hash 凭据并持久化至 sessionStorage，浏览器无凭据时置灰降级）与 useFloatingMode Hook；在 QuickAnswerPanel 工具栏增加「浮窗模式」切换按钮，拆分共用 QuickAnswerCard 并新增紧凑浮窗视图 QuickAnswerFloatingView（显示「共享屏幕不可见」/「共享隐藏未生效」状态、复用 useQuickAnswer 远程收音与自动回答及最近 2 条识别），接入 App.tsx 浮窗分支与 quickAnswerFloating.css，同步构建 frontend/dist。
- `2026-12-10`: 业务模块 [`desktop_packaging`](modules/desktop_packaging/README.md) 新增功能特性【**快捷浮窗窗口控制与屏幕共享隐藏**】: 新增 desktop/internal/windowctl 包提供本地回环窗口控制服务（127.0.0.1 随机端口、X-Desktop-Token 随机令牌校验与当前后端 Origin 白名单）及 WindowController，实现快速回答浮窗（420x680 靠当前屏幕右侧置顶、保存/恢复原窗口几何与最大化状态）和基于 Win32 SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE=0x11) 的屏幕共享隐藏（含 Win10 2004/build>=19041 检测与读回校验）；Wails 主窗口注册专用类名 TXHYMeetingSummaryWindow，App.GetDesktopBridge() 经启动页 URL hash 向外部源 React 注入控制凭据；需通过 scripts/build_desktop.ps1 完整打包并实测屏幕共享隐藏效果。
- `2026-12-10`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**「API & 声纹库」设置页排版优化**】: 采用铺满工作区宽度的双独立列布局（左列：AI 接口配置 + 团队声纹库；右列：硬件/离线模型/ASR + 数据与模型存储位置），窄屏（<1024px）自动折叠为单列；各卡片统一引入分区标题与虚线分隔、底部操作按钮栏（.settings-card-actions）与反馈提示样式（.settings-feedback）；VoiceprintCard 拆分为多人分离设置、录入新声纹与已注册声纹三分区并改用紧凑空状态；HardwareAsrCard 为离线 ONNX 模型下载按钮补全标签对齐下拉框；设置页样式独立抽离至 settings.css 并同步更新 frontend/dist。
- `2026-12-09`: 业务模块 [`desktop_packaging`](modules/desktop_packaging/README.md) 新增功能特性【**自定义数据存储文件夹与热切换迁移**】: 新增 data_location.json 路径指针与 src/core/storage_migrator.py，支持在「API & 声纹库」SettingsPanel 新增的 StorageLocationCard 中指定或通过原生 Windows 文件夹框选择数据存储位置，勾选迁移现有数据时先对 SqliteStorageRepo 执行 WAL checkpoint 与关闭锁，原子拷贝 config.yaml（同步还原相对路径）、data/（会议库与 Markdown 归档）及 models/（已下载离线模型），并通过 AppContainer.rebuild_for_data_directory 保持 EventBus 原地热切换；Wails 系统托盘同步支持打开自定义目录，同步重打安装包与 frontend/dist。
- `2026-12-09`: 业务模块 [`desktop_packaging`](modules/desktop_packaging/README.md) 新增功能特性【**Windows 桌面端打包与按需模型下载安装包**】: 新增 src/shared/paths.py 实现只读打包资源与 %APPDATA% 用户数据目录隔离；main.py 与 routes_config.py 适配 --mcp-stdio、--host/--port、is_frozen 探测与受 Token 保护的 POST /api/system/shutdown 优雅停机；新建 desktop/ (Wails v2 Go 桌面壳：单实例互斥、系统托盘最小化/恢复/退出、JobObject 子进程管理) 及 build/txhy-server.spec、build/installer.nsi、scripts/build_desktop.ps1，输出不含离线模型的轻量化 Windows 安装包 TXHYMeetingSummary-amd64-installer.exe，由用户在客户端界面一键下载所需模型。
- `2026-12-09`: 新增业务模块 [**Windows 桌面端与安装包构建** (`desktop_packaging`)](modules/desktop_packaging/README.md)。
- `2026-12-09`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**历史记录全选切换与批量删除二次确认弹窗**】: 重构 HistoryPanel 批量选择栏：保留左侧「全选」Checkbox（覆盖含空记录在内的当前列表，支持半选态与二次点击取消全选）并移除冗余的「全选有内容」与「反选」按钮；新增 ConfirmBatchDeleteModal 与「批量删除」入口，删除前弹窗展示待删场次与自动跳过监听中场次提醒，确认后通过 useMeetingWorkspace.deleteMeetings 并发调用 DELETE /api/meetings/{id}、统一刷新列表并清理关联的联合问答上下文，同步重建 frontend/dist。
- `2026-12-09`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**独显大模型 (GPU) 一键安装向导与独立界面模型下载**】: 新增 src/shared/gpu_installer.py 与根目录 install_gpu.bat，提供 NVIDIA 显卡与 ModelScope 模型缓存检测、一键安装脚本动态导出（GET /api/config/gpu/install-script）及独显大模型后台预下载（POST /api/config/gpu/models/download）；前端新增 GpuSetupModal（顶部直接展示 3 步直给式安装/下载教程与 4 项实时自检）并在切换 GPU 模式缺少依赖时自动引导，在 TopControlBar 与 HardwareAsrCard 支持界面一键下载独显模型与脚本，同步重建 frontend/dist。
- `2026-12-09`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**独立「AI 快速回答」Tab 与远程声音连续监听问答**】: 在 workbenchNav 与 App 新增独立「AI 快速回答」Tab（窄屏为「快速回答」）；新增 QuickAnswerListener 与 /api/quick-answer/{status,start,stop,stream,config}，支持专收远程 Loopback 音频（会议中复用多订阅键 pipeline_tap、待机开独立流）、VAD 自动断句转写推送 quick_answer.transcript，并自动/手动流式生成带外语译文与可复制话术的 AI 快速回答文案（默认通用助手，可选结合当前会议内容）；支持点击「重答」原地清空旧内容/报错并流式覆盖刷新、单卡删除，以及点击标题栏角色标签弹出 QuickAnswerRoleModal 自定义角色定位与背景偏好并持久化至 config.yaml，同步更新 frontend/dist。
- `2026-12-09`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**生成完整会议纪要二次确认弹窗防误触**】: 新增 ConfirmGenerateSummaryModal 并接入 SummaryHeaderControls：点击「生成完整纪要」前弹出确认弹窗，展示当前会议主题、逐字稿发言条数（turnCount）与输出篇幅；若已存在完整纪要则提示将覆盖旧内容，取消不发起生成请求，确认后再流式执行 /summarize/stream，同步重建 frontend/dist。
- `2026-12-09`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**历史记录界面重构、时间默认命名与 AI 命名实时同步**】: 重构 HistoryPanel 并拆分 HistoryCard：新增关键词搜索、全部/含纪要筛选、选中高亮批量工具栏、按日期分组时间轴（今天/昨天/具体日期）及四段式等高对齐卡片（时长徽章、柔和状态胶囊与单行对齐底栏）；前端默认标题改为 会议 YYYY-MM-DD HH:mm 并监听 meeting.title_updated 实时刷新顶栏、保存横幅与历史卡片，同步重建 frontend/dist。
- `2026-12-09`: 业务模块 [`meeting_summarizer`](modules/meeting_summarizer/README.md) 新增功能特性【**会议时间默认命名与结束后 AI 自动总结命名**】: 新增 src/core/meeting_naming.py 统一生成 会议 YYYY-MM-DD HH:mm 默认标题并识别静态占位名；MeetingSummarizer 新增 generate_meeting_title 优先基于纪要或采样逐字稿提炼简洁主题；routes_meeting.stop_meeting 通过 AppContainer.spawn_background_task 在停麦落库后异步生成并更新会议名称、同步 .md 归档及广播 meeting.title_updated（严格保护用户自定义名称）。
- `2026-12-09`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**增量生成会议纪要开关与停止监听加载反馈**】: 拆分 SummaryHeaderControls 并在「实时增量纪要」旁新增默认开启的「增量生成」Switch（通过 PUT /api/config/summary 持久化）；关闭时禁用手动「实时增量纪要」按钮并更新空状态文案；TopControlBar 在停止监听排空与收尾增量生成期间展示「停止中...」loading 防连点状态，同步重建 frontend/dist。
- `2026-12-09`: 业务模块 [`meeting_summarizer`](modules/meeting_summarizer/README.md) 新增功能特性【**结束监听自动执行最后一次增量生成与全局增量开关**】: LLMConfig 新增 enable_incremental_summary（默认 True），支持 PUT /api/config/summary 持久化开关；MeetingPipeline.stop_meeting 在排空 ASR 队列后若开关开启且存在有效发言与 API Key，自动执行最后一次游标增量生成并同步归档；关闭开关时定时循环、结束监听及 POST /summarize(incremental=True) 均不生成增量纪要。
- `2026-12-09`: 业务模块 [`meeting_mcp`](modules/meeting_mcp/README.md) 新增功能特性【**通用 MCP 服务标识统一 (ai-meeting-summary)**】: 将 MeetingMcpService 默认 server_name 及 routes_mcp GET /mcp 返回名称统一为 ai-meeting-summary，并通过只读属性 MeetingMcpService.server_name 消除重复硬编码；同步将 FastAPI title 与默认会议记录标题去平台化。
- `2026-12-09`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**通用会议纪要品牌与无平台化文案统一**】: 将页面 title、空白逐字稿引导、默认会议标题（AI 会议纪要）、ASR 热词示例及 McpGuideCard 一键安装 AI 提示文案全面去平台化为「AI 会议笔记（通用会议纪要助手）」与 ai-meeting-summary，保留既有运行环境兼容性。
- `2026-12-09`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**独立 MCP 使用指南页签、AI 一键安装文案与复制成功反馈**】: 在 workbenchNav 与 App 新增独立顶层「MCP 使用指南」Tab（窄屏为「MCP」），将 McpGuideCard 从 SettingsPanel 迁出独立展示；在卡片顶部新增「一键复制给 AI 帮我装 MCP」提示词文案区块（含动态 URL、Python 路径、cwd 与工具校验指引），并为卡片内所有复制按钮接入 AntD message.success 全局复制成功气泡与按钮 2 秒态反馈，同步构建 frontend/dist。
- `2026-12-09`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**MCP 接入状态与安装使用指南卡片**】: 新增 GET /api/config/mcp 接口动态返回本机 Streamable HTTP URL、Python 解释器路径、项目 cwd 与工具清单；在 SettingsPanel（「API & 声纹库」页签）新增全宽 McpGuideCard 卡片，提供 HTTP 与 Stdio 两种方式的一键复制 JSON 配置、接入步骤与提问示例，同步更新 frontend/dist 构建产物。
- `2026-12-09`: 业务模块 [`meeting_mcp`](modules/meeting_mcp/README.md) 新增功能特性【**Streamable HTTP 与 Stdio 双传输 MCP 纪要服务**】: 新增传输无关的 MeetingMcpService（提供 list_meetings、get_meeting_summary 支持 final/incremental/auto/both、generate_meeting_summary、get_meeting_transcript、get_merged_summaries 及 meeting:// 资源），挂载 FastAPI POST/GET/DELETE /mcp 与独立 python -m src.mcp_stdio 命令行入口，支持可选 Bearer Token 校验与生成后归档/WS 推送联动。
- `2026-12-09`: 新增业务模块 [**MCP 外部 AI 接入服务** (`meeting_mcp`)](modules/meeting_mcp/README.md)。
- `2026-12-08`: 业务模块 [`web_ui`](modules/web_ui/README.md) 新增功能特性【**历史/已结束会议内容展示退出查看**】: useMeetingWorkspace 抽取 resetWorkspaceState 并新增 closeCurrentMeeting（含 SSE 流 AbortController 中止保护与监听态拦截），在 TopControlBar 与 HistoryPanel 当前高亮卡片同步提供「退出查看」按钮，支持一键退出单场会议内容展示恢复空白工作台且不误清跨会议联合问答上下文。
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
