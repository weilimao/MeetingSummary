<#
.SYNOPSIS
    从 release-notes.md 中提取指定版本（如 v0.2.0）的更新说明，输出为 GitHub Release 正文文件。
.DESCRIPTION
    匹配形如 "### v0.2.0 ..." 的标题，截取至下一个 "### v" 标题或 "---" 分隔线之前；
    未匹配到时输出通用说明，保证发布流程不中断。
#>
param(
    [Parameter(Mandatory = $true)][string]$Version,
    [string]$Source = "",
    [string]$Output = ""
)

$ErrorActionPreference = "Stop"

# Windows PowerShell 5.1 在 param 默认值中无法使用 $PSScriptRoot，故在脚本体内解析默认路径
$ProjectRoot = Split-Path -Parent $PSScriptRoot
if (-not $Source) { $Source = Join-Path $ProjectRoot "release-notes.md" }
if (-not $Output) { $Output = Join-Path $ProjectRoot "build\release_body.md" }

$cleanVersion = $Version.Trim().TrimStart("v", "V")
$headingPattern = "^\s*#{2,4}\s+v?" + [Regex]::Escape($cleanVersion) + "(\s|$)"
$nextHeadingPattern = "^\s*#{2,4}\s+v?\d+\.\d+"

$bodyLines = New-Object System.Collections.Generic.List[string]
if (Test-Path $Source) {
    $lines = Get-Content -Path $Source -Encoding UTF8
    $capturing = $false
    foreach ($line in $lines) {
        if (-not $capturing) {
            if ($line -match $headingPattern) {
                $capturing = $true
                $bodyLines.Add($line)
            }
            continue
        }
        if ($line -match $nextHeadingPattern -or $line.Trim() -eq "---") {
            break
        }
        $bodyLines.Add($line)
    }
} else {
    Write-Warning "未找到更新日志文件: $Source"
}

if ($bodyLines.Count -eq 0) {
    Write-Warning "release-notes.md 中未找到 v$cleanVersion 的更新说明，使用通用正文"
    $bodyLines.Add("### v$cleanVersion")
    $bodyLines.Add("")
    $bodyLines.Add("- 常规功能优化与问题修复。")
}

$outDir = Split-Path -Parent $Output
if ($outDir -and -not (Test-Path $outDir)) {
    New-Item -ItemType Directory -Force -Path $outDir | Out-Null
}
$utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllText($Output, (($bodyLines -join "`n").TrimEnd() + "`n"), $utf8NoBom)
Write-Host "已生成 Release 正文: $Output ($($bodyLines.Count) 行)"
