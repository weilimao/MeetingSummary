# 腾讯会议 AI 纪要助手 (TXHYMeetingSummary)

基于 **Windows 双路音频采集（WASAPI Loopback + 麦克风）+ 声纹角色识别 + OpenAI / Anthropic 双格式总结引擎** 构建的腾讯会议 AI 纪要助手，支持在可视化界面中自由切换两种运行模式：

1. **通用无独显模式 (CPU，默认)**：基于 `sherpa-onnx`（SenseVoiceSmall ONNX + 3D-Speaker CAM++ ONNX），**无需独立显卡和 CUDA**，任意 Windows 笔记本开箱即用，支持界面一键下载离线模型（约 256MB）。
2. **独立显卡大模型模式 (GPU)**：基于 `FunASR`（`paraformer-zh` + `ct-punc` + 热词 + `CAM++` CUDA），适合配备 NVIDIA 独立显卡（如 RTX 5070 等，需额外安装 `torch cu128` + `funasr`）的设备追求更高识别上限。

## 核心能力

- **零限制监听任意腾讯会议**：通过 Windows WASAPI Loopback 捕获远端会议音频，结合麦克风通道物理隔离「我」与远端参会人，无需主持人或企业管理员权限。
- **按角色说话与声纹底库**：会中自动聚类区分 `发言人 1 / 2 / ...`，支持点击姓名一键标注角色并保存到本地声纹底库，下次开会听到同一声音自动识别姓名与角色。
- **双格式 AI API 接入**：同时支持 **OpenAI 格式**（`/v1/chat/completions`）与 **Anthropic 格式**（`/v1/messages`），支持会中实时增量总结、会后分角色结构化纪要及会中流式追问。

## 快速启动

1. 双击 `start.bat` 或运行：
   ```powershell
   $env:USERPROFILE\.conda\envs\txhy-summary\python.exe main.py
   ```
2. 浏览器访问 `http://127.0.0.1:8765`，在顶部即可切换「通用无独显模式 (CPU)」或「独立显卡大模型模式 (GPU)」。
3. 若首次使用「通用无独显模式」，点击界面顶部的「一键下载模型」即可自动拉取离线 ONNX 模型；若需启用「独立显卡大模型模式」，可按需在 `txhy-summary` 环境中补装 PyTorch `cu128` 与 `funasr`、`modelscope`。

## 挂载到腾讯会议「应用」侧边栏（可选）

如果确认你的腾讯会议客户端版本 **≥ 3.45.10**，可使用本机 `tmeet` CLI 将本工具挂载到会中「应用」侧边栏（宽 375px 已做自适应适配）：

```powershell
tmeet app set --homepage "http://127.0.0.1:8765" --sdk-name "AI会议笔记" --layout-style sidebar
```
*(修改后需退出当前会议重新加入生效。)*
