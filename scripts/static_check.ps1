# 对 RRC-M4 固件里 B1/B2 改过的文件跑 cppcheck（依赖已修复的 static-analysis skill）
#
# 用法：
#   .\scripts\static_check.ps1
#   .\scripts\static_check.ps1 -Full
#   $env:CPPCHECK_PATH = "C:\tools\cppcheck\cppcheck.exe"; .\scripts\static_check.ps1
param(
    [string]$Cppcheck = $env:CPPCHECK_PATH,
    [string]$SourceDir = (Join-Path $PSScriptRoot '..\firmware\rrc-m4-src'),
    [string]$SkillScript = (Join-Path $env:USERPROFILE '.agents\skills\static-analysis\scripts\static_analyzer.py'),
    [switch]$Full
)

$ErrorActionPreference = 'Stop'

if(-not $Cppcheck) {
    $found = Get-Command cppcheck -ErrorAction SilentlyContinue
    if($found) { $Cppcheck = $found.Source }
}
if(-not $Cppcheck) {
    throw '找不到 cppcheck：设置环境变量 CPPCHECK_PATH 或用 -Cppcheck 指定'
}
if(-not (Test-Path $SkillScript)) {
    throw "找不到 static_analyzer.py：$SkillScript"
}

$SourceDir = (Resolve-Path $SourceDir).Path
$includeFile = Join-Path $env:TEMP 'termite_cppcheck_includes.txt'
$dirs = Get-ChildItem $SourceDir -Recurse -Directory | Where-Object {
    $_.FullName -notmatch '\\MDK-ARM\\(Objects|Listings|RosRobotControllerM4)' -and
    (Get-ChildItem $_.FullName -Filter *.h -File -ErrorAction SilentlyContinue)
}
$lines = $dirs | ForEach-Object { "-I$($_.FullName)" }
[System.IO.File]::WriteAllLines($includeFile, $lines, (New-Object System.Text.UTF8Encoding($false)))
Write-Host "include dirs: $($lines.Count) -> $includeFile" -ForegroundColor DarkGray

$files = @(
    'Hiwonder\System\gamepad_ctrl.c',
    'Hiwonder\USB_HOST\usbh_xinput.c',
    'Hiwonder\USB_HOST\xinput_parse.c',
    'Hiwonder\System\host_watchdog.c',
    'Hiwonder\System\gampad_handle.c',
    'Hiwonder\System\packet_handle.c',
    'Hiwonder\System\app.c',
    'Hiwonder\Portings\packet_porting.c',
    'Core\Src\freertos.c',
    'USB_HOST\App\usb_host.c'
) | ForEach-Object { Join-Path $SourceDir $_ }

$env:CPPCHECK_PATH = $Cppcheck
$argv = @('--cppcheck', '--source') + $files + @(
    '--include-file', $includeFile,
    '--define', 'USE_HAL_DRIVER', 'STM32F407xx', 'LV_CONF_INCLUDE_SIMPLE', 'LV_LVGL_H_INCLUDE_SIMPLE',
    '__GNUC__=9', '__GNUC_MINOR__=3', '__GNUC_PATCHLEVEL__=1',
    '--enable', 'all', '--inconclusive', '--check-level', 'exhaustive'
)
if(-not $Full) { $argv += '--summary' }

& python $SkillScript @argv
exit $LASTEXITCODE
