@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PS_SCRIPT=%~dp0scripts\build_desktop.ps1"
set "INSTALLER=%~dp0dist\TXHYMeetingSummary-amd64-installer.exe"

if not exist "%PS_SCRIPT%" (
  echo [ERROR] 未找到打包脚本: %PS_SCRIPT%
  pause
  exit /b 1
)

where npm >nul 2>nul
if errorlevel 1 (
  echo [ERROR] 未检测到 npm，请先安装 Node.js 并加入 PATH。
  pause
  exit /b 1
)

rem wails 默认安装在 %USERPROFILE%\go\bin，若不在 PATH 中则自动补充
where wails >nul 2>nul
if errorlevel 1 (
  if exist "%USERPROFILE%\go\bin\wails.exe" set "PATH=%USERPROFILE%\go\bin;%PATH%"
)

echo ============================================
echo  AI 会议笔记 桌面端一键打包
echo  可选参数: -SkipFrontendBuild  -KeepWorkDirs
echo ============================================
echo.

powershell -NoProfile -ExecutionPolicy Bypass -File "%PS_SCRIPT%" %*
set "EXIT_CODE=%ERRORLEVEL%"

echo.
if "%EXIT_CODE%"=="0" (
  echo [OK] 打包成功，安装包: %INSTALLER%
) else (
  echo [ERROR] 打包失败，退出码 %EXIT_CODE%，请查看上方日志。
)
pause
exit /b %EXIT_CODE%
