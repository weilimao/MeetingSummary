@echo off
chcp 65001 >nul
setlocal
echo ============================================================
echo   AI 会议笔记 - 独显大模型 (GPU) 一键安装向导
echo   安装源模式：国内清华镜像加速 + PyTorch CUDA 12.8
echo ============================================================
echo.
echo [提示] 安装前请确保已关闭正在运行的 AI 会议笔记窗口，避免文件占用。
echo.
cd /d "%~dp0"
set "PYTHON=%USERPROFILE%\.conda\envs\txhy-summary\python.exe"
if not exist "%PYTHON%" (
  echo [ERROR] 未找到独立环境 txhy-summary: "%PYTHON%"
  echo 请先按 README 创建 txhy-summary Conda 环境后再运行本脚本。
  if not defined TXHY_NO_PAUSE pause
  exit /b 1
)
echo 使用 Python 环境: "%PYTHON%"
echo.
echo [1/4] 检查并升级 pip...
"%PYTHON%" -m pip install --upgrade pip -i https://pypi.tuna.tsinghua.edu.cn/simple --trusted-host pypi.tuna.tsinghua.edu.cn
if errorlevel 1 (
  echo [WARN] pip 升级失败，将尝试使用当前 pip 继续安装...
)
echo.
echo [2/4] 安装 PyTorch CUDA 12.8 加速引擎 (约 2.5GB，请保持网络畅通耐心等待)...
"%PYTHON%" -m pip install --upgrade torch torchaudio --index-url https://download.pytorch.org/whl/cu128
if errorlevel 1 (
  echo [ERROR] PyTorch CUDA 安装失败，请检查网络连接或重试。
  if not defined TXHY_NO_PAUSE pause
  exit /b 1
)
echo.
echo [3/4] 安装 FunASR 与 ModelScope 大模型推理框架...
"%PYTHON%" -m pip install --upgrade funasr modelscope "numpy>=1.26.4,<2.3.0" -i https://pypi.tuna.tsinghua.edu.cn/simple --trusted-host pypi.tuna.tsinghua.edu.cn
if errorlevel 1 (
  echo [ERROR] FunASR / ModelScope 安装失败，请检查网络或尝试切换安装源。
  if not defined TXHY_NO_PAUSE pause
  exit /b 1
)
echo.
echo [4/4] 预下载独显大模型权重 (Paraformer-zh + ct-punc + CAM++) 并校验 CUDA...
if exist "src\shared\gpu_installer.py" (
  "%PYTHON%" -m src.shared.gpu_installer --precache
) else (
  "%PYTHON%" -c "import torch, funasr; print('CUDA_AVAILABLE=', torch.cuda.is_available()); print('FUNASR_READY=True')"
)
if errorlevel 1 (
  echo [WARN] 依赖已安装，但模型预下载未完全成功；你仍可启动软件后在界面内一键下载独显模型。
)
echo.
echo [验证] 正在校验显卡 CUDA 与 FunASR 环境...
"%PYTHON%" -c "import torch, funasr; cuda_ok = torch.cuda.is_available(); gpu = torch.cuda.get_device_name(0) if cuda_ok else '未检测到CUDA'; print(f'[OK] funasr 已就绪 | CUDA={cuda_ok} | GPU={gpu}')"
if errorlevel 1 (
  echo [ERROR] 环境校验未通过，请查看上方报错信息。
  if not defined TXHY_NO_PAUSE pause
  exit /b 1
)
echo.
echo ============================================================
echo   安装完成！现在请重新双击 start.bat 启动 AI 会议笔记，
echo   在界面顶部或「API & 声纹库」中切换为「独显大模型 (GPU)」即可使用。
echo ============================================================
if not defined TXHY_NO_PAUSE pause
exit /b 0
