<#
.SYNOPSIS
    一键构建 TXHYMeetingSummary 桌面端可执行程序与 Windows NSIS 安装包（不内置模型）。
#>
param(
    [string]$PythonExe = "$env:USERPROFILE\.conda\envs\txhy-summary\python.exe",
    [string]$MakensisExe = "C:\Program Files (x86)\NSIS\makensis.exe",
    [string]$Version = "",
    [string]$InstallerName = "",
    [switch]$SkipFrontendBuild,
    [switch]$KeepWorkDirs
)

$ErrorActionPreference = "Stop"
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$FrontendDir = Join-Path $ProjectRoot "frontend"
$DesktopDir = Join-Path $ProjectRoot "desktop"
$BuildDir = Join-Path $ProjectRoot "build"
$DistDir = Join-Path $ProjectRoot "dist"
$PyWorkDir = Join-Path $BuildDir "pyinstaller_work"
$PyDistDir = Join-Path $BuildDir "pyinstaller_dist"
$SpecFile = Join-Path $BuildDir "txhy-server.spec"
$NsiFile = Join-Path $BuildDir "installer.nsi"
$WailsJson = Join-Path $DesktopDir "wails.json"

# 版本号解析：显式 -Version（CI 传入 Tag，如 v0.2.0）优先，否则读取 desktop/wails.json productVersion
if (-not $Version) {
    $Version = (Get-Content -Path $WailsJson -Raw -Encoding UTF8 | ConvertFrom-Json).info.productVersion
}
$DisplayVersion = $Version.Trim().TrimStart("v", "V")
if ($DisplayVersion -notmatch '^\d+\.\d+\.\d+') {
    throw "版本号格式无效（需形如 1.2.3 或 v1.2.3）: $Version"
}
# NSIS VIProductVersion 仅接受 4 段纯数字（去除 -beta 等预发布后缀）
$NumericParts = @(($DisplayVersion -replace '[-+].*$', '').Split('.') | Select-Object -First 4)
while ($NumericParts.Count -lt 4) { $NumericParts += "0" }
$NsisVersion = ($NumericParts -join '.')

if (-not $InstallerName) {
    $InstallerName = "TXHYMeetingSummary-amd64-installer.exe"
}
$InstallerOut = Join-Path $DistDir $InstallerName
Write-Host "构建版本: v$DisplayVersion (NSIS $NsisVersion) -> $InstallerName"

if (-not (Test-Path $PythonExe)) {
    throw "未找到 Python 解释器: $PythonExe"
}
if (-not (Test-Path $MakensisExe)) {
    $cmd = Get-Command makensis -ErrorAction SilentlyContinue
    if ($cmd) {
        $MakensisExe = $cmd.Source
    } else {
        throw "未找到 NSIS (makensis.exe): $MakensisExe"
    }
}

Write-Host "[1/5] 检查工具链..."
& $PythonExe -m PyInstaller --version | Out-Null
if ($LASTEXITCODE -ne 0) { throw "当前环境未安装 PyInstaller，请先执行: $PythonExe -m pip install pyinstaller" }
wails version | Out-Null
if ($LASTEXITCODE -ne 0) { throw "未检测到 wails CLI" }

if (-not $SkipFrontendBuild) {
    Write-Host "[2/5] 构建 React 前端产物 (frontend/dist)..."
    Push-Location $FrontendDir
    try {
        npm run build
        if ($LASTEXITCODE -ne 0) { throw "frontend 构建失败" }
    } finally {
        Pop-Location
    }
} else {
    Write-Host "[2/5] 跳过前端构建，复用已有 frontend/dist"
}

Write-Host "[3/5] 使用 PyInstaller (--onedir) 打包 Python 后端 Sidecar (不含 models)..."
if (Test-Path $PyWorkDir) { Remove-Item -Recurse -Force $PyWorkDir }
if (Test-Path $PyDistDir) { Remove-Item -Recurse -Force $PyDistDir }
& $PythonExe -m PyInstaller --noconfirm --clean --workpath $PyWorkDir --distpath $PyDistDir $SpecFile
if ($LASTEXITCODE -ne 0) { throw "PyInstaller 打包失败" }

$BackendOut = Join-Path $PyDistDir "txhy-server\txhy-server.exe"
if (-not (Test-Path $BackendOut)) {
    throw "未找到 PyInstaller 输出文件: $BackendOut"
}

Write-Host "[4/5] 使用 Wails v2 构建桌面端主程序..."
Push-Location $DesktopDir
try {
    wails build -clean -platform windows/amd64 -o TXHYMeetingSummary.exe -ldflags "-X main.buildVersion=$DisplayVersion"
    if ($LASTEXITCODE -ne 0) { throw "Wails 构建失败" }
} finally {
    Pop-Location
}

$DesktopExe = Join-Path $DesktopDir "build\bin\TXHYMeetingSummary.exe"
if (-not (Test-Path $DesktopExe)) {
    throw "未找到 Wails 输出文件: $DesktopExe"
}

Write-Host "[5/5] 使用 NSIS 生成 Windows 安装包..."
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
& $MakensisExe "/INPUTCHARSET" "UTF8" "/DPRODUCT_VERSION=$NsisVersion" "/DDISPLAY_VERSION=$DisplayVersion" "/DDIST_OUT=$InstallerOut" "/DDESKTOP_EXE_PATH=$DesktopExe" "/DBACKEND_DIR_PATH=$(Join-Path $PyDistDir 'txhy-server')" "/DICON_PATH=$(Join-Path $DesktopDir 'build\windows\icon.ico')" $NsiFile
if ($LASTEXITCODE -ne 0) { throw "NSIS 安装包编译失败" }

if (-not $KeepWorkDirs) {
    if (Test-Path $PyWorkDir) { Remove-Item -Recurse -Force $PyWorkDir }
}

$SizeMb = [Math]::Round((Get-Item $InstallerOut).Length / 1MB, 2)
Write-Host ""
Write-Host "打包完成！安装包位置: $InstallerOut ($SizeMb MB)"
