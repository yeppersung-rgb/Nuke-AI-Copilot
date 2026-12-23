$ErrorActionPreference = "Stop"

$RootDir = Split-Path -Parent $PSScriptRoot
$SourcePkg = Join-Path $RootDir "nuke_ai_copilot"
$NukeDir = Join-Path $env:USERPROFILE ".nuke"
$TargetPkg = Join-Path $NukeDir "nuke_ai_copilot"
$MenuPy = Join-Path $NukeDir "menu.py"

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "   Nuke AI Copilot 一键安装程序" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

if (-not (Test-Path $SourcePkg)) {
    throw "未找到插件源码目录: $SourcePkg"
}

if (-not (Test-Path $NukeDir)) {
    New-Item -ItemType Directory -Path $NukeDir -Force | Out-Null
}

Write-Host "[1/2] 正在复制插件文件到 $TargetPkg ..." -ForegroundColor Yellow
if (Test-Path $TargetPkg) {
    Remove-Item -Path $TargetPkg -Recurse -Force
}
Copy-Item -Path $SourcePkg -Destination $TargetPkg -Recurse -Force

Write-Host "[2/2] 正在注册到 $MenuPy ..." -ForegroundColor Yellow
$StartMarker = "# >>> Nuke AI Copilot >>>"
$EndMarker   = "# <<< Nuke AI Copilot <<<"

$Block = @"
$StartMarker
try:
    import nuke_ai_copilot.entry as _nuke_ai_copilot_entry
    _nuke_ai_copilot_entry.register_nuke_ui()
except Exception as _nac_err:
    import traceback
    print("[Nuke AI Copilot] Failed to load:", _nac_err)
    traceback.print_exc()
$EndMarker
"@

$Existing = ""
if (Test-Path $MenuPy) {
    $Existing = Get-Content -Path $MenuPy -Raw -Encoding UTF8
}

$Pattern = "(?s)\r?\n?$([regex]::Escape($StartMarker)).*?$([regex]::Escape($EndMarker))\r?\n?"
$Cleaned = [regex]::Replace($Existing, $Pattern, "").TrimEnd()

if ($Cleaned.Length -gt 0) {
    $Updated = "$Cleaned`r`n`r`n$Block`r`n"
} else {
    $Updated = "$Block`r`n"
}

[System.IO.File]::WriteAllText($MenuPy, $Updated, (New-Object System.Text.UTF8Encoding($false)))

Write-Host ""
Write-Host "安装完成！" -ForegroundColor Green
Write-Host "请重启 Nuke，通过以下任一方式打开面板：" -ForegroundColor White
Write-Host "  1. 顶部菜单：AI Copilot -> 打开 Nuke AI Copilot (快捷键 Alt+Shift+A)" -ForegroundColor Gray
Write-Host "  2. 任意 Pane 右上角菜单 -> Windows -> Custom -> Nuke AI Copilot（可自由停靠）" -ForegroundColor Gray
