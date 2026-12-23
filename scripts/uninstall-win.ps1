$ErrorActionPreference = "Stop"

$NukeDir = Join-Path $env:USERPROFILE ".nuke"
$TargetPkg = Join-Path $NukeDir "nuke_ai_copilot"
$MenuPy = Join-Path $NukeDir "menu.py"

Write-Host "========================================" -ForegroundColor Cyan
Write-Host "   Nuke AI Copilot 一键卸载程序" -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan

if (Test-Path $TargetPkg) {
    Write-Host "[1/2] 正在移除 $TargetPkg ..." -ForegroundColor Yellow
    Remove-Item -Path $TargetPkg -Recurse -Force
} else {
    Write-Host "[1/2] 未检测到已安装的插件目录，跳过。" -ForegroundColor Gray
}

$StartMarker = "# >>> Nuke AI Copilot >>>"
$EndMarker   = "# <<< Nuke AI Copilot <<<"

if (Test-Path $MenuPy) {
    Write-Host "[2/2] 正在清理 $MenuPy 中的注册代码 ..." -ForegroundColor Yellow
    $Existing = Get-Content -Path $MenuPy -Raw -Encoding UTF8
    $Pattern = "(?s)\r?\n?$([regex]::Escape($StartMarker)).*?$([regex]::Escape($EndMarker))\r?\n?"
    $Cleaned = [regex]::Replace($Existing, $Pattern, "").TrimEnd() + "`r`n"
    [System.IO.File]::WriteAllText($MenuPy, $Cleaned, (New-Object System.Text.UTF8Encoding($false)))
}

Write-Host ""
Write-Host "卸载完成！你的配置与聊天记录仍保留在 ~/.nuke-ai-copilot（如需彻底删除可手动移除）。" -ForegroundColor Green
