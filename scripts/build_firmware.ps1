# 编译 RRC-M4 固件并生成可追溯的发布产物
#
# 用法：
#   .\scripts\build_firmware.ps1
#   .\scripts\build_firmware.ps1 -Incremental
#   .\scripts\build_firmware.ps1 -Uv4 "D:\Keil_v5\UV4\UV4.exe"
#
# 产物目录：firmware\build\<时间>_<git短哈希>\
#   RosRobotControllerM4.hex / .axf / .map
#   manifest.json（commit、大小、SHA256、Code/RO/RW/ZI）
param(
    [string]$Project = (Join-Path $PSScriptRoot '..\firmware\rrc-m4-src\MDK-ARM\RosRobotControllerM4.uvprojx'),
    [string]$OutRoot = (Join-Path $PSScriptRoot '..\firmware\build'),
    [string]$Uv4 = $env:UV4_PATH,
    [switch]$Incremental,
    [int]$TimeoutSec = 600
)

$ErrorActionPreference = 'Stop'

function Resolve-Uv4 {
    param([string]$Configured)
    if($Configured -and (Test-Path $Configured)) { return (Resolve-Path $Configured).Path }
    $candidates = @(
        'C:\Keil_v5\UV4\UV4.exe',
        'C:\Keil\UV4\UV4.exe',
        "$env:ProgramFiles\Keil_v5\UV4\UV4.exe"
    )
    foreach($c in $candidates) {
        if(Test-Path $c) { return $c }
    }
    throw '找不到 UV4.exe：请用 -Uv4 指定，或设置环境变量 UV4_PATH'
}

function Resolve-Fromelf {
    param([string]$Uv4Path)
    $candidates = @(
        (Join-Path (Split-Path $Uv4Path -Parent) '..\ARM\ARMCLANG\bin\fromelf.exe'),
        'C:\Keil_v5\ARM\ARMCLANG\bin\fromelf.exe',
        "$env:ProgramFiles\Keil_v5\ARM\ARMCLANG\bin\fromelf.exe"
    )
    foreach($c in $candidates) {
        if(Test-Path $c) { return (Resolve-Path $c).Path }
    }
    return $null
}

$Project = (Resolve-Path $Project).Path
$Uv4 = Resolve-Uv4 $Uv4
$targetName = [System.IO.Path]::GetFileNameWithoutExtension($Project)
$projectDir = Split-Path $Project -Parent
$artifactDir = Join-Path $projectDir $targetName

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path

$commit = 'nogit'
$dirty = $false
try {
    $raw = git -C $repoRoot rev-parse --short HEAD 2>$null
    $commit = ($raw | Out-String).Trim()
    if(-not $commit) { $commit = 'nogit' }
    $status = git -C $repoRoot status --porcelain 2>$null
    $dirty = [bool](($status | Out-String).Trim())
} catch {
    $commit = 'nogit'
}

$patchFiles = @(Get-ChildItem (Join-Path $repoRoot 'firmware\patches') -Filter '*.patch' |
    Sort-Object Name)
$patches = @()
foreach($p in $patchFiles) {
    $patches += [ordered]@{
        file   = $p.Name
        sha256 = (Get-FileHash $p.FullName -Algorithm SHA256).Hash
    }
}
$patchHash = $null
$p3 = $patches | Where-Object { $_.file -like '0003-*' } | Select-Object -First 1
if($p3) {
    $patchHash = $p3.sha256
}

$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
if(-not (Test-Path $OutRoot)) {
    New-Item -ItemType Directory -Force -Path $OutRoot | Out-Null
}
$bundle = Join-Path (Resolve-Path $OutRoot).Path "${stamp}_${commit}"
New-Item -ItemType Directory -Force -Path $bundle | Out-Null

$log = Join-Path $bundle 'build.log'
$mode = if($Incremental) { '-b' } else { '-r' }
$argList = @($mode, "`"$Project`"", '-j0', '-o', "`"$log`"")

Write-Host "project : $Project"
Write-Host "uv4     : $Uv4"
Write-Host "mode    : $(if($Incremental){'incremental'}else{'rebuild'})"
Write-Host "bundle  : $bundle"

$proc = Start-Process -FilePath $Uv4 -ArgumentList $argList -PassThru -WindowStyle Hidden
$deadline = (Get-Date).AddSeconds($TimeoutSec)
$text = ''
while((Get-Date) -lt $deadline) {
    if(Test-Path $log) {
        $text = Get-Content $log -Raw -ErrorAction SilentlyContinue
        if($text -and $text -match 'Build Time Elapsed') { break }
    }
    if($proc.HasExited -and (Test-Path $log)) {
        Start-Sleep -Seconds 1
        $text = Get-Content $log -Raw -ErrorAction SilentlyContinue
        break
    }
    Start-Sleep -Seconds 2
}

if(-not $text) {
    throw "构建超时或没有日志：$log"
}

$resultMatch = [regex]::Match($text, '(\d+) Error\(s\),\s*(\d+) Warning\(s\)')
if(-not $resultMatch.Success) {
    Write-Host ($text | Select-Object -Last 30)
    throw "无法从编译日志解析结果：$log"
}

$errors = [int]$resultMatch.Groups[1].Value
$warnings = [int]$resultMatch.Groups[2].Value

if($errors -gt 0) {
    Write-Host ($text | Select-Object -Last 30)
    throw "编译失败：$errors 个错误，日志 $log"
}

# 增量构建时 Keil 日志可能没有 Program Size，退回到 fromelf 读取 axf
$code = $null
$ro = 0
$rw = 0
$zi = 0
$sizeSource = 'log'
$sizeMatch = [regex]::Match($text, 'Program Size:\s*Code=(\d+)\s+RO-data=(\d+)\s+RW-data=(\d+)\s+ZI-data=(\d+)')
if($sizeMatch.Success) {
    $code = [int]$sizeMatch.Groups[1].Value
    $ro = [int]$sizeMatch.Groups[2].Value
    $rw = [int]$sizeMatch.Groups[3].Value
    $zi = [int]$sizeMatch.Groups[4].Value
} else {
    $axfPath = Join-Path $artifactDir "$targetName.axf"
    $fromelf = Resolve-Fromelf $Uv4
    if($fromelf -and (Test-Path $axfPath)) {
        $z = & $fromelf --text -z $axfPath 2>&1 | Out-String
        # 列：Code(inc. data) | 其中 data | RO Data | RW Data | ZI Data | Debug
        $m = [regex]::Match($z, '(?m)^\s*(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+(\d+)\s+')
        if($m.Success) {
            $code = [int]$m.Groups[1].Value
            $ro = [int]$m.Groups[3].Value
            $rw = [int]$m.Groups[4].Value
            $zi = [int]$m.Groups[5].Value
            $sizeSource = 'fromelf'
        }
    }
}
if($null -eq $code) {
    Write-Host ($text | Select-Object -Last 30)
    throw "无法读取固件大小：$log"
}

$files = @{}
foreach($ext in @('.hex', '.axf', '.map')) {
    $name = "$targetName$ext"
    $src = Join-Path $artifactDir $name
    if(-not (Test-Path $src)) {
        if($ext -eq '.map') { continue }  # map 可选
        throw "缺少产物：$src"
    }
    $dst = Join-Path $bundle $name
    Copy-Item $src $dst -Force
    $hash = (Get-FileHash $dst -Algorithm SHA256).Hash
    $files[$ext.TrimStart('.')] = [ordered]@{
        file   = $name
        bytes  = (Get-Item $dst).Length
        sha256 = $hash
    }
}

$manifest = [ordered]@{
    built_at     = (Get-Date).ToString('o')
    git_commit   = $commit
    git_dirty    = $dirty
    patch_sha256 = $patchHash
    patches      = $patches
    project      = $Project
    uv4          = $Uv4
    rebuild      = (-not [bool]$Incremental)
    size         = [ordered]@{ code = $code; ro_data = $ro; rw_data = $rw; zi_data = $zi; source = $sizeSource }
    errors       = $errors
    warnings     = $warnings
    artifacts    = $files
}
$manifestPath = Join-Path $bundle 'manifest.json'
$manifest | ConvertTo-Json -Depth 6 | Set-Content -Path $manifestPath -Encoding UTF8

Write-Host ''
Write-Host '构建成功' -ForegroundColor Green
if($dirty) {
    Write-Host '警告：工作树有未提交改动，manifest 的 git_commit 不是最终状态' -ForegroundColor Yellow
}
Write-Host ("  Code={0}  RO={1}  RW={2}  ZI={3}  ({4} Error, {5} Warning)" -f $code, $ro, $rw, $zi, $errors, $warnings)
Write-Host ("  hex  {0}  {1}" -f $files['hex'].sha256, $files['hex'].file)
Write-Host ("  axf  {0}  {1}" -f $files['axf'].sha256, $files['axf'].file)
Write-Host ("  manifest: {0}" -f $manifestPath)
Write-Host ''
Write-Host '烧录前请确认：' -ForegroundColor DarkYellow
Write-Host '  1) hex 的 manifest 里 git_commit 与当前源码一致'
Write-Host '  2) 烧录后拔掉 ST-Link，再插手柄接收器'
