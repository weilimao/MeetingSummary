# 业务模块说明：Windows 桌面端与安装包构建 (desktop_packaging)

> **所属业务域**: Desktop Packaging  
> **维护状态**: 活跃维护 (Active)  
> **最后更新日期**: 2026-12-14

---

## 1. 模块定位与业务职责 (Module Scope & Responsibility)
基于 Wails v2 (Go) 桌面壳、PyInstaller 后端 Sidecar 与 NSIS 安装包提供原生桌面窗口、系统托盘、单实例唤醒、用户数据路径隔离及按需模型下载能力。

---

## 2. 核心业务流程与交互时序 (Business Flow & Sequence)

```mermaid
sequenceDiagram
    autonumber
    actor User as 桌面用户
    participant Shell as TXHYMeetingSummary.exe (Wails v2)
    participant Lock as singleinstance / tray
    participant Sidecar as backend/txhy-server.exe (FastAPI)
    participant AppData as "%APPDATA%/TXHYMeetingSummary"

    User->>Shell: 启动桌面端
    Shell->>Lock: TryLock("TXHYMeetingSummary-Desktop")
    alt 已有实例运行
        Lock-->>User: 激活已有窗口并退出新进程
    else 首次实例
        Shell->>Sidecar: CREATE_NO_WINDOW + JobObject 启动 (--host 127.0.0.1 --port 8765)
        Sidecar->>AppData: 首次从 config.example.yaml 初始化配置，挂载 data/ 与 models/
        Shell->>Sidecar: 轮询 GET /health
        Sidecar-->>Shell: 200 {"status": "ok"}
        Shell-->>User: WebView2 携带 #txhy_ctl & #txhy_token 跳转 http://127.0.0.1:<port>
    end
    User->>Shell: 「AI 快速回答」点击「浮窗模式」
    Shell->>Shell: 校验 X-Desktop-Token 与 Origin 白名单 (127.0.0.1)
    Shell->>Shell: WindowController 置顶 420x680 靠右 + SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE)
    User->>Shell: 打开「关于」页签检查/下载更新
    Shell->>Shell: update.Manager 查询 GitHub Releases (weilimao/MeetingSummary) 并流式缓存至 %LOCALAPPDATA%
    User->>Shell: 点击「立即安装」
    Shell->>Shell: SHA256 校验通过后 ShellExecuteW("runas", "/S /D=<当前安装目录>") 拉起 NSIS
    Shell->>Lock: 触发 QuitApp() 优雅停机 Sidecar
    Lock-->>User: NSIS .onInit 定位历史安装目录（或 /D=）覆盖安装并从原位置自启新版
    User->>Lock: 托盘点击「退出程序」
    Lock->>Sidecar: POST /api/system/shutdown (X-Shutdown-Token)
    Sidecar-->>Lock: AppContainer.shutdown() 落盘收口并退出
```

### 已知限制与注意事项
- **安全约束**：窗口控制 HTTP 服务仅绑定 `127.0.0.1` 随机端口，启动生成随机 24 字节 `X-Desktop-Token`，仅放行当前后端 URL 的 `Origin`，不扩大 Wails `BindingsAllowedOrigins`。
- **多屏定位限制**：`winc.ControlBase.SetPos` 以当前显示器工作区偏移定位，而 `WindowGetPosition` 返回虚拟屏绝对坐标，跨副屏退出浮窗恢复原位置时可能受虚拟屏原点偏移影响。
- **已知问题**：桌面端启动页跳转至外部源（`http://127.0.0.1:<port>`）后页面不注入 `window.go`，因此 `StorageLocationCard` 中的 `window.go.main.App.SelectDataDirectory` 分支实际会回退至后端目录选择接口（本次未改动）。

---

## 3. 已实现功能特性清单 (Implemented Features)

<!-- FEATURE_LIST_START -->
### Windows 桌面端打包与按需模型下载安装包
- **实现时间**: 2026-12-09
- **业务功能概述**: 新增 src/shared/paths.py 实现只读打包资源与 %APPDATA% 用户数据目录隔离；main.py 与 routes_config.py 适配 --mcp-stdio、--host/--port、is_frozen 探测与受 Token 保护的 POST /api/system/shutdown 优雅停机；新建 desktop/ (Wails v2 Go 桌面壳：单实例互斥、系统托盘最小化/恢复/退出、JobObject 子进程管理) 及 build/txhy-server.spec、build/installer.nsi、scripts/build_desktop.ps1，输出不含离线模型的轻量化 Windows 安装包 TXHYMeetingSummary-amd64-installer.exe，由用户在客户端界面一键下载所需模型。
- **核心入口/代码关联**: `src/shared/paths.py, main.py, desktop/main.go, desktop/app.go, desktop/internal/sidecar/manager.go, build/txhy-server.spec, build/installer.nsi, scripts/build_desktop.ps1`

### 自定义数据存储文件夹与热切换迁移
- **实现时间**: 2026-12-09
- **业务功能概述**: 新增 data_location.json 路径指针与 src/core/storage_migrator.py，支持在「API & 声纹库」SettingsPanel 新增的 StorageLocationCard 中指定或通过原生 Windows 文件夹框选择数据存储位置，勾选迁移现有数据时先对 SqliteStorageRepo 执行 WAL checkpoint 与关闭锁，原子拷贝 config.yaml（同步还原相对路径）、data/（会议库与 Markdown 归档）及 models/（已下载离线模型），并通过 AppContainer.rebuild_for_data_directory 保持 EventBus 原地热切换；Wails 系统托盘同步支持打开自定义目录，同步重打安装包与 frontend/dist。
- **核心入口/代码关联**: `src/shared/paths.py, src/shared/config.py, src/core/storage_migrator.py, src/api/container.py, src/api/routes_config.py, frontend/src/components/settings/StorageLocationCard.tsx, desktop/app.go`

### 快捷浮窗窗口控制与屏幕共享隐藏
- **实现时间**: 2026-12-10
- **业务功能概述**: 新增 desktop/internal/windowctl 包提供本地回环窗口控制服务（127.0.0.1 随机端口、X-Desktop-Token 随机令牌校验与当前后端 Origin 白名单）及 WindowController，实现快速回答浮窗（420x680 靠当前屏幕右侧置顶、保存/恢复原窗口几何与最大化状态）和基于 Win32 SetWindowDisplayAffinity(WDA_EXCLUDEFROMCAPTURE=0x11) 的屏幕共享隐藏（含 Win10 2004/build>=19041 检测与读回校验）；Wails 主窗口注册专用类名 TXHYMeetingSummaryWindow，App.GetDesktopBridge() 经启动页 URL hash 向外部源 React 注入控制凭据；需通过 scripts/build_desktop.ps1 完整打包并实测屏幕共享隐藏效果。
- **核心入口/代码关联**: `desktop/internal/windowctl/constants.go, desktop/internal/windowctl/controller.go, desktop/internal/windowctl/wails_ops.go, desktop/internal/windowctl/affinity_windows.go, desktop/internal/windowctl/server.go, desktop/main.go, desktop/app.go, desktop/frontend/index.html`

### 双击打包入口 build_desktop.bat
- **实现时间**: 2026-12-10
- **业务功能概述**: 在项目根目录新增 UTF-8 无 BOM + CRLF 编码的 Windows 批处理脚本 build_desktop.bat，支持双击运行或透传 -SkipFrontendBuild / -KeepWorkDirs 等参数调用 scripts/build_desktop.ps1；运行前自动校验 npm 与脚本存在性、在 PATH 缺失时自动补充 %USERPROFILE%\go\bin（wails.exe），并在构建完成后输出安装包路径与退出码并暂停提示。
- **核心入口/代码关联**: `build_desktop.bat, scripts/build_desktop.ps1`

### GitHub Actions 自动发布与桌面端应用内静默更新
- **实现时间**: 2026-12-10
- **业务功能概述**: 修正 .gitignore 跟踪 build/txhy-server.spec 与 build/installer.nsi，新增 .github/workflows/build.yml、release-notes.md 与 scripts/extract_release_notes.ps1 支持 v* Tag 自动构建 Windows 安装包并发布 GitHub Release；新增 desktop/version.go 与 desktop/internal/update 包（系统代理、语义版本对比、%LOCALAPPDATA% 缓存与 SHA256 校验、ShellExecuteW runas /S 静默安装），通过 windowctl.Server.Mount 暴露受 X-Desktop-Token 保护的 /api/app/info、/api/app/open-url 与 /api/update/* 接口；installer.nsi 增加锁等待、清理旧 backend 与静默升级自启逻辑，sidecar 向后端注入 TXHY_APP_VERSION。
- **核心入口/代码关联**: `.github/workflows/build.yml, .gitignore, release-notes.md, scripts/extract_release_notes.ps1, scripts/build_desktop.ps1, build/installer.nsi, build/txhy-server.spec, desktop/version.go, desktop/update_wiring.go, desktop/main.go, desktop/app.go, desktop/internal/update/, desktop/internal/windowctl/server.go, desktop/internal/sidecar/manager.go`

### 安装与静默更新自动定位历史安装目录
- **实现时间**: 2026-12-11
- **业务功能概述**: 修复 `build/installer.nsi` 在 `.onInit` 先执行 `SetRegView 64` 后从 64 位（及 32 位兼容）HKLM 卸载注册表读取 `InstallLocation`/`UninstallString` 回填 `$INSTDIR` 并尊重命令行 `/D=`，在静默升级重启前重置 `SetOutPath "$INSTDIR"`；`desktop/internal/update/installer_windows.go` 新增 `resolveInstallArgs` 在检测到同级 `uninstall.exe` 时自动附带 `/S /D=<当前安装目录>`，确保手动覆写安装与应用内更新重启均落盘并启动于原选择目录；补充 Go/Python 单元测试。
- **核心入口/代码关联**: `build/installer.nsi, desktop/internal/update/installer_windows.go, desktop/internal/update/installer_windows_test.go, tests/unit/test_desktop_paths_and_cli.py`

### macOS 跨平台桌面端与双通道音频兼容
- **实现时间**: 2026-12-14
- **业务功能概述**: 抽象 create_audio_source / list_audio_devices 跨平台音频采集工厂并新增 MacOSDualAudioSource（支持 macOS 14.2+ CoreAudio Process Tap 原生内录助手与 sounddevice + BlackHole 虚拟声卡双模采集）；paths.py 与 app.go 适配 ~/Library/Application Support 路径隔离与 Finder 目录打开；routes_config.py 新增 osascript 目录选择并隔离 CUDA 独显安装接口；desktop/ 补齐 Darwin 单实例 flock、菜单栏托盘、进程组清理、.app/Contents/Resources/backend 探测、CGo NSWindowSharingNone 防截屏及 Info.plist/entitlements.plist；新增 scripts/build_macos.sh、scripts/macos/txhy_audio_tap.swift 与 .github/workflows/build.yml macos-latest 自动打包发布任务。
- **核心入口/代码关联**: `src/core/audio_capture.py, src/core/audio_capture_mac.py, src/shared/paths.py, desktop/app.go, desktop/main.go, desktop/internal/, scripts/build_macos.sh, .github/workflows/build.yml`

### v0.2.0 版本元数据对齐与发布日志
- **实现时间**: 2026-12-14
- **业务功能概述**: 在 release-notes.md 顶部新增 ### v0.2.0 更新日志（macOS 桌面端、历史记录「告诉 AI」MCP 弹窗、模型列表动态获取与虚拟列表选择组件），同步更新 src/shared/version.py DEFAULT_APP_VERSION、desktop/wails.json productVersion 与 pyproject.toml version 为 0.2.0，并通过 extract_release_notes.ps1 预检验证 GitHub Release 正文提取。
- **核心入口/代码关联**: `release-notes.md, src/shared/version.py, desktop/wails.json, pyproject.toml, .github/workflows/build.yml`

### v0.2.1 版本元数据对齐与发布日志
- **实现时间**: 2026-12-14
- **业务功能概述**: 在 release-notes.md 顶部新增 ### v0.2.1 更新日志（桌面端启动自动更新弹窗与一键下载重启升级），同步更新 src/shared/version.py DEFAULT_APP_VERSION、desktop/wails.json productVersion、pyproject.toml version 与 frontend/package.json version 为 0.2.1，并通过 extract_release_notes.ps1 预检验证 GitHub Release 正文提取。
- **核心入口/代码关联**: `release-notes.md, src/shared/version.py, desktop/wails.json, pyproject.toml, frontend/package.json, .github/workflows/build.yml`

### v0.2.2 版本元数据对齐与发布日志
- **实现时间**: 2026-12-21
- **业务功能概述**: 在 release-notes.md 顶部新增 ### v0.2.2 更新日志（Windows 耳机切换远端声音自动重绑、双端仲裁及音频设备选择与真实状态告警），同步更新 src/shared/version.py DEFAULT_APP_VERSION、desktop/wails.json productVersion、pyproject.toml version 与 frontend/package.json version 为 0.2.2，并通过 extract_release_notes.ps1 预检验证 GitHub Release 正文提取。
- **核心入口/代码关联**: `release-notes.md, src/shared/version.py, desktop/wails.json, pyproject.toml, frontend/package.json, .github/workflows/build.yml`

### 桌面端按需独立下载安装 GPU 运行模块与子进程 IPC
- **实现时间**: 2026-12-21
- **业务功能概述**: 保持主安装包轻量化，新增外置受管 GPU 运行时（gpu_runtime_paths / gpu_worker_script / gpu_runtime_bootstrap / gpu_runtime_installer）支持在用户可写目录免 Admin/免 Conda 一键下载便携 Python 3.12 Embeddable、PyTorch cu128（含 RTX 50 系列 sm_120 内核冒烟校验）、FunASR 与 ModelScope 及可选大模型权重，支持国内/官方多镜像回退、实时进度、取消与标记文件防误删卸载；新增 gpu_worker_client（RemoteFunASREngine / RemoteCamPlusPlusEngine）经 127.0.0.1 随机端口与 X-Worker-Token 通信并随 JobObject/shutdown 自动释放显存；routes_gpu_runtime 暴露 /api/config/gpu/runtime/*。
- **核心入口/代码关联**: `src/shared/gpu_runtime_paths.py, src/shared/gpu_worker_script.py, src/shared/gpu_runtime_bootstrap.py, src/shared/gpu_runtime_installer.py, src/adapters/gpu_worker_client.py, src/api/routes_gpu_runtime.py, src/api/container.py, src/api/routes_config.py, src/api/server.py`

### storage.audio_dir 路径隔离与目录迁移适配
- **实现时间**: 2026-12-23
- **业务功能概述**: StorageConfig 新增 audio_dir/enable_turn_audio/audio_bitrate_preset/audio_retention_days（默认关闭），并在 normalize_config_paths、save_config 与 storage_migrator._rewrite_migrated_config 中补齐 audio_dir 相对路径解析与归一化；零新增第三方依赖，PyInstaller _soundfile_data 原生兼容 Windows/macOS。
- **核心入口/代码关联**: `src/shared/config.py, src/core/storage_migrator.py, config.example.yaml`

<!-- FEATURE_LIST_END -->

---

## 4. 关键设计、类与核心接口 (Core Interfaces & Domain Models)

| 分类 (Type) | 符号/类名 (Symbol / Class) | 代码路径 (Code Path) | 职责简述 (Role) |
| :--- | :--- | :--- | :--- |
<!-- SYMBOL_TABLE_START -->
| 路径隔离与目录指针 | `is_frozen`, `get_bundle_root`, `get_default_data_root`, `get_data_root`, `load_custom_data_dir`, `save_custom_data_dir`, `to_portable_data_path`, `ensure_user_config_file` | `src/shared/paths.py`, `src/shared/config.py` | 分离只读资源目录（`_MEIPASS`）与可写用户目录（Windows `%APPDATA%` / macOS `~/Library/Application Support`），支持 `data_location.json` 自定义存储目录持久化及 `config.yaml` 相对路径还原 |
| 数据迁移与热切换 | `validate_target_directory`, `migrate_data_directory`, `AppContainer.rebuild_for_data_directory`, `SqliteStorageRepo.checkpoint`, `update_storage_location`, `browse_storage_directory` | `src/core/storage_migrator.py`, `src/api/container.py`, `src/adapters/sqlite_repo.py`, `src/api/routes_config.py` | 执行 SQLite WAL `checkpoint` 落盘后安全迁移 `config.yaml`（含 `storage.audio_dir` 归一化）、`data/` 与 `models/`，校验权限与父子目录冲突并保持 `EventBus` 原地热切换容器 |
| 后端 CLI 与优雅停机 | `build_arg_parser`, `main`, `graceful_shutdown` (`POST /api/system/shutdown`) | `main.py`, `src/api/server.py` | 支持 `--host`/`--port`/`--mcp-stdio` 子命令、无黑窗日志重定向及受 `TXHY_SHUTDOWN_TOKEN` 校验的优雅停机 |
| 桌面壳与进程守护 | `App` (`OpenDataDir`, `SelectDataDirectory`, `GetDesktopBridge`, `OpenExternalURL`), `sidecar.Manager` (`ResolveBackendExecutable`, `backendCandidatePaths`), `tray.SetupTray`, `singleinstance.TryLock` | `desktop/main.go`, `desktop/app.go`, `desktop/internal/` | Wails v2 桌面窗口（Windows WebView2 / macOS WKWebView）、单实例锁（Named Mutex / `flock`）、系统托盘、`.app/Contents/Resources/backend` 与 `backend\txhy-server.exe` 探测、Finder/Explorer 目录打开及进程组/JobObject 子进程清理 |
| 浮窗控制与防截屏 | `windowctl.Controller`, `windowctl.WindowController`, `windowctl.CaptureGuard`, `windowctl.Server` (`Mount`) | `desktop/internal/windowctl/` | 127.0.0.1 回环 HTTP 服务（`X-Desktop-Token` + Origin 校验）、`Mount` 扩展路由挂载、保存/恢复窗口几何与置顶、Win10 2004+ `SetWindowDisplayAffinity(0x11)` 及 macOS CGo `NSWindow.sharingType=NSWindowSharingNone` 屏幕共享隐藏 |
| 自动更新与版本流水线 | `resolveAppVersion`, `update.Manager`, `update.GitHubSource`, `SelectInstallerAsset`, `update.ShellInstaller`, `update.Routes`, `update.OpenURLHandler`, `.github/workflows/build.yml`, `extract_release_notes.ps1` | `desktop/version.go`, `desktop/update_wiring.go`, `desktop/internal/update/`, `.github/workflows/build.yml`, `scripts/extract_release_notes.ps1`, `release-notes.md` | Tag `v*` 自动在 `windows-latest` 与 `macos-latest` 打包并发布 GitHub Release；支持系统代理、GitHub 最新版本检查与按 OS/Arch 匹配 `.exe`/`.dmg`、Windows 静默升级与 macOS 手动下载指引 |
| 打包构建流水线 | `txhy-server.spec`, `installer.nsi`, `build_desktop.ps1`, `build_desktop.bat`, `build_macos.sh`, `txhy_audio_tap.swift` | `build/txhy-server.spec`, `build/installer.nsi`, `scripts/build_desktop.ps1`, `build_desktop.bat`, `scripts/build_macos.sh`, `scripts/macos/txhy_audio_tap.swift`, `desktop/build/darwin/` | PyInstaller `--onedir` 冻结（按平台条件收集 `pyaudiowpatch`/`sounddevice`；Windows 双端探测 `src/core/windows_audio_endpoints.py` 为纯 `ctypes` 零新增依赖）+ Wails + Windows NSIS / macOS `.app` & `.dmg`（含 `Info.plist` 麦克风/系统音频权限声明与可选 CoreAudio Process Tap 助手） |
| 外置受管 GPU 运行时 | `check_runtime_path_health`, `save_custom_gpu_runtime_dir`, `write_worker_script`, `patch_embeddable_pth`, `resolve_pip_wheel_url`, `run_managed_precache`, `GpuRuntimeInstaller`, `GpuWorkerManager`, `RemoteFunASREngine`, `RemoteCamPlusPlusEngine`, `create_gpu_runtime_router` | `src/shared/gpu_runtime_paths.py`, `src/shared/gpu_worker_script.py`, `src/shared/gpu_runtime_bootstrap.py`, `src/shared/gpu_runtime_installer.py`, `src/adapters/gpu_worker_client.py`, `src/api/routes_gpu_runtime.py` | 桌面端安装后按需下载便携 Python 3.12 + PyTorch `cu128`（含 `sm_120` 冒烟校验）+ FunASR/ModelScope 至可写目录（升级主程序不丢失），通过 `127.0.0.1` 随机端口 + `X-Worker-Token` 进程隔离执行 ASR 与 CAM++ 声纹推理 |
<!-- SYMBOL_TABLE_END -->

---

## 5. 模块依赖与外部交互 (Dependencies & Interactions)

- **上游调用方 (Inbound Callers)**:
  - Windows 桌面用户双击安装与启动（[installer.nsi](file:///e:/GPT/TXHYMeetingSummary/build/installer.nsi) / [desktop/main.go](file:///e:/GPT/TXHYMeetingSummary/desktop/main.go)）
  - 外部 MCP 客户端（通过 `--mcp-stdio` 参数调用冻结后端）
- **下游依赖组件 (Outbound Dependencies)**:
  - `web_ui`（FastAPI 托管 `frontend/dist` 与 `/api/config`、`ModelDownloadManager` 按需下载模型）
  - `meeting_mcp`（通过 `main.py --mcp-stdio` 复用 `src/mcp_stdio.py`）
- **跨模块交互规范**:
  - 严禁将开发环境 `config.yaml`、`data/` 或 `models/` 打入安装包；源码直跑与测试模式下路径行为保持原样。

---

## 6. 模块变更历史 (Change History)

<!-- MODULE_CHANGELOG_START -->
- `2026-12-23`: 实现业务功能点【storage.audio_dir 路径隔离与目录迁移适配】。
- `2026-12-21`: 实现业务功能点【桌面端按需独立下载安装 GPU 运行模块与子进程 IPC】。
- `2026-12-21`: 实现业务功能点【v0.2.2 版本元数据对齐与发布日志】。
- `2026-12-14`: 实现业务功能点【v0.2.1 版本元数据对齐与发布日志】。
- `2026-12-14`: 实现业务功能点【v0.2.0 版本元数据对齐与发布日志】。
- `2026-12-14`: 实现业务功能点【macOS 跨平台桌面端与双通道音频兼容】。
- `2026-12-11`: 实现业务功能点【安装与静默更新自动定位历史安装目录】。
- `2026-12-10`: 实现业务功能点【GitHub Actions 自动发布与桌面端应用内静默更新】。
- `2026-12-10`: 实现业务功能点【双击打包入口 build_desktop.bat】。
- `2026-12-10`: 实现业务功能点【快捷浮窗窗口控制与屏幕共享隐藏】。
- `2026-12-09`: 实现业务功能点【自定义数据存储文件夹与热切换迁移】。
- `2026-12-09`: 实现业务功能点【Windows 桌面端打包与按需模型下载安装包】。
- `2026-12-09`: 初始化业务模块架构说明文档。
<!-- MODULE_CHANGELOG_END -->
