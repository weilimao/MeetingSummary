@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PYTHON=%USERPROFILE%\.conda\envs\txhy-summary\python.exe"
if not exist "%PYTHON%" (
  echo [ERROR] 未找到独立环境 txhy-summary，请先创建 Conda 环境。
  pause
  exit /b 1
)
set "DEV_URL=http://localhost:5173/static/"
set "PROD_URL=http://127.0.0.1:8765"
set "HAS_NPM="
where npm >nul 2>nul && set "HAS_NPM=1"
if not defined HAS_NPM goto :fallback_prod
if not exist "%~dp0frontend\node_modules" goto :fallback_prod

echo 启动 AI 会议笔记（开发热更新模式）: %DEV_URL%
set "STARTED_VITE=0"
powershell -NoProfile -Command "if (Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue) { exit 0 } else { exit 1 }" >nul 2>nul
if errorlevel 1 (
  set "STARTED_VITE=1"
  start "TXHY-Vite-Dev" /min /d "%~dp0frontend" cmd /c "npm run dev -- --strictPort"
) else (
  echo [INFO] 检测到 5173 端口已有前端开发服务，直接复用。
)
if not "%TXHY_NO_BROWSER%"=="1" (
  start "" /b powershell -NoProfile -Command "for ($i = 0; $i -lt 30; $i++) { if ((Get-NetTCPConnection -LocalPort 5173 -State Listen -EA SilentlyContinue) -and (Get-NetTCPConnection -LocalPort 8765 -State Listen -EA SilentlyContinue)) { break }; Start-Sleep -Milliseconds 300 }; Start-Process '%DEV_URL%'"
)
"%PYTHON%" main.py
set "APP_EXIT=%ERRORLEVEL%"
if "%STARTED_VITE%"=="1" taskkill /fi "WINDOWTITLE eq TXHY-Vite-Dev*" /t /f >nul 2>nul
exit /b %APP_EXIT%

:fallback_prod
echo [INFO] 未检测到 npm 或 frontend\node_modules，回退至静态构建模式: %PROD_URL%
if not "%TXHY_NO_BROWSER%"=="1" start "" "%PROD_URL%"
"%PYTHON%" main.py
