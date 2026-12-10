# 烧录 RRC-M4 固件（带 manifest/SHA256 校验）
#
# 用法：
#   .\scripts\flash_firmware.ps1 -DryRun
#   .\scripts\flash_firmware.ps1
#   .\scripts\flash_firmware.ps1 -Hex firmware\build\...\RosRobotControllerM4.hex
#
# 默认选 firmware\build 下最新的非 repro 包，校验 hex 的 SHA256 与 manifest。
# 烧录后请：拔掉 ST-Link → 再插手柄接收器（冷启动最稳）。
param(
    [string]$Hex = "",
    [string]$Target = "stm32f407vetx",
    [string]$Pyocd = "",
    [switch]$DryRun,
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path


function Resolve-Pyocd {
    param([string]$Configured)
    if($Configured -and (Test-Path $Configured)) { return (Resolve-Path $Configured).Path }
    $cmd = Get-Command pyocd -ErrorAction SilentlyContinue
    if($cmd) { return $cmd.Source }
    foreach($p in @(
        'D:\Python3.12\Scripts\pyocd.exe',
        "$env:USERPROFILE\AppData\Roaming\Python\Scripts\pyocd.exe"
    )) {
        if(Test-Path $p) { return $p }
    }
    throw '找不到 pyocd：请安装 pyocd 或用 -Pyocd 指定'
}


if(-not $Hex) {
    $Hex = Get-ChildItem (Join-Path $repo 'firmware\build') -Recurse -Filter 'RosRobotControllerM4.hex' -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch '[\\/]repro_' } |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if(-not $Hex -or -not (Test-Path $Hex)) {
    throw '找不到 hex：先运行 .\scripts\build_firmware.ps1，或用 -Hex 指定'
}
$Hex = (Resolve-Path $Hex).Path
$bundle = Split-Path $Hex -Parent
$manifestPath = Join-Path $bundle 'manifest.json'

$hash = (Get-FileHash $Hex -Algorithm SHA256).Hash
Write-Host "hex     : $Hex"
Write-Host "sha256  : $hash"

if(Test-Path $manifestPath) {
    $m = Get-Content $manifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
    Write-Host ("manifest: commit={0} dirty={1} code={2} ro={3} rw={4} zi={5}" -f `
        $m.git_commit, $m.git_dirty, $m.size.code, $m.size.ro_data, $m.size.rw_data, $m.size.zi_data)

    if($m.artifacts.hex.sha256 -and $m.artifacts.hex.sha256 -ne $hash) {
        if($Force) {
            Write-Warning 'hex SHA256 与 manifest 不一致（-Force 继续）'
        } else {
            throw "hex SHA256 与 manifest 不一致：$($m.artifacts.hex.sha256)"
        }
    }
    if($m.git_dirty -eq $true) {
        Write-Warning 'manifest 标记工作树 dirty：这个 hex 不是干净提交构建的'
    }
} else {
    if($Force) {
        Write-Warning '没有 manifest.json（-Force 继续）'
    } else {
        throw "没有 manifest.json：$manifestPath（确认 hex 来源，或用 -Force）"
    }
}

if($DryRun) {
    Write-Host 'dry-run：校验通过，未烧录' -ForegroundColor Green
    exit 0
}

$pyocdExe = Resolve-Pyocd $Pyocd
Write-Host "pyocd   : $pyocdExe"
Write-Host '检查 ST-Link ...'

$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
try {
    $probeOut = (& $pyocdExe list 2>&1 | Out-String)
    $probeCode = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $prevEap
}

if($probeOut -match 'No available debug probes' -or $probeOut -notmatch 'ST-Link|STLink|stlink') {
    Write-Host $probeOut
    throw '未检测到 ST-Link：请接好 SWD + USB，并确认板子供电'
}

Write-Host '开始烧录 ...'
$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
try {
    & $pyocdExe flash -t $Target $Hex
    $flashCode = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $prevEap
}

if($flashCode -ne 0) {
    throw "烧录失败（pyocd exit $flashCode）"
}

Write-Host ''
Write-Host '烧录完成' -ForegroundColor Green
Write-Host '下一步：'
Write-Host '  1) 拔掉 ST-Link（插着会和手柄接收器抢供电）'
Write-Host '  2) 再插手柄接收器（冷启动最稳）'
Write-Host '  3) 1M 串口确认 IMU / GAMEPAD 帧'
