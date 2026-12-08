@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHON=%USERPROFILE%\.conda\envs\txhy-summary\python.exe"
if not exist "%PYTHON%" (
  echo [ERROR] 未找到独立环境 txhy-summary，请先创建 Conda 环境。
  pause
  exit /b 1
)
echo 启动腾讯会议 AI 纪要助手: http://127.0.0.1:8765
start "" http://127.0.0.1:8765
"%PYTHON%" main.py
