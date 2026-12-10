# 可复现构建验证：厂商源码 + 补丁 → 重新编译 → 对比 hex
#
# 用法：
#   .\scripts\verify_reproducible_build.ps1 -VendorSource C:\path\to\RosRobotControllerM4-armclang
#   .\scripts\verify_reproducible_build.ps1 -VendorSource ... -ReferenceHex ...\RosRobotControllerM4.hex
#
# 退出码：0 = 一致；1 = 构建失败或 hex 不一致。
param(
    [Parameter(Mandatory = $true)]
    [string]$VendorSource,
    [string]$ReferenceHex,
    [string]$Uv4 = $env:UV4_PATH,
    [switch]$Keep,
    [int]$TimeoutSec = 600
)

$ErrorActionPreference = 'Stop'

function Resolve-Uv4 {
    param([string]$Configured)
    if($Configured -and (Test-Path $Configured)) { return (Resolve-Path $Configured).Path }
    foreach($c in @('C:\Keil_v5\UV4\UV4.exe', 'C:\Keil\UV4\UV4.exe',
                    "$env:ProgramFiles\Keil_v5\UV4\UV4.exe")) {
        if(Test-Path $c) { return $c }
    }
    throw '找不到 UV4.exe：请用 -Uv4 指定，或设置 UV4_PATH'
}

$repo = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$VendorSource = (Resolve-Path $VendorSource).Path
$Uv4 = Resolve-Uv4 $Uv4
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$work = Join-Path ([System.IO.Path]::GetTempPath()) "termite-repro-$stamp"
$src = Join-Path $work 'src'

New-Item -ItemType Directory -Force -Path $work | Out-Null
Write-Host "vendor : $VendorSource"
Write-Host "work   : $src"

robocopy $VendorSource $src /E /NFL /NDL /NJH /NJS /NP | Out-Null
if($LASTEXITCODE -ge 8) { throw "robocopy 失败：$LASTEXITCODE" }

Write-Host 'applying patches ...'
& (Join-Path $repo 'firmware\apply_patches.ps1') -SourceDir $src
if($LASTEXITCODE -ne 0) { throw '补丁应用失败' }

$proj = Join-Path $src 'MDK-ARM\RosRobotControllerM4.uvprojx'
$log = Join-Path $work 'build.log'
if(-not (Test-Path $proj)) { throw "找不到工程：$proj" }

Write-Host 'building (full rebuild) ...'
$proc = Start-Process -FilePath $Uv4 -ArgumentList @('-r', "`"$proj`"", '-j0', '-o', "`"$log`"") -PassThru -WindowStyle Hidden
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
if(-not $text) { throw "构建超时：$log" }

$result = [regex]::Match($text, '(\d+) Error\(s\),\s*(\d+) Warning\(s\)')
$size = [regex]::Match($text, 'Program Size:\s*Code=(\d+)\s+RO-data=(\d+)\s+RW-data=(\d+)\s+ZI-data=(\d+)')
if(-not $result.Success -or -not $size.Success) {
    Write-Host ($text | Select-Object -Last 30)
    throw "无法解析构建结果：$log"
}
$errors = [int]$result.Groups[1].Value
$warnings = [int]$result.Groups[2].Value
if($errors -gt 0) {
    Write-Host ($text | Select-Object -Last 30)
    throw "构建失败：$errors 个错误"
}

$hex = Join-Path $src 'MDK-ARM\RosRobotControllerM4\RosRobotControllerM4.hex'
if(-not (Test-Path $hex)) { throw "找不到 hex：$hex" }
$hash = (Get-FileHash $hex -Algorithm SHA256).Hash
$code = [int]$size.Groups[1].Value
$ro = [int]$size.Groups[2].Value
$rw = [int]$size.Groups[3].Value
$zi = [int]$size.Groups[4].Value

Write-Host ''
Write-Host ("重建结果：Code={0} RO={1} RW={2} ZI={3} ({4} Error, {5} Warning)" -f $code, $ro, $rw, $zi, $errors, $warnings)
Write-Host "hex sha256: $hash"

$ok = $true
if(-not $ReferenceHex) {
    $ReferenceHex = Get-ChildItem (Join-Path $repo 'firmware\build') -Recurse -Filter 'RosRobotControllerM4.hex' -ErrorAction SilentlyContinue |
        Where-Object { $_.FullName -notmatch '[\\/]repro_' } |
        Sort-Object LastWriteTime -Descending | Select-Object -First 1 -ExpandProperty FullName
}
if($ReferenceHex -and (Test-Path $ReferenceHex)) {
    $refHash = (Get-FileHash (Resolve-Path $ReferenceHex).Path -Algorithm SHA256).Hash
    Write-Host "reference : $ReferenceHex"
    Write-Host "ref sha256: $refHash"
    if($hash -eq $refHash) {
        Write-Host '结果：PASS（hex 完全一致）' -ForegroundColor Green
    } else {
        Write-Host '结果：FAIL（hex 不一致）' -ForegroundColor Red
        $ok = $false
    }

    $manifest = Join-Path (Split-Path (Resolve-Path $ReferenceHex).Path -Parent) 'manifest.json'
    if(Test-Path $manifest) {
        $m = Get-Content $manifest -Raw -Encoding UTF8 | ConvertFrom-Json
        Write-Host ("reference size: Code={0} RO={1} RW={2} ZI={3}" -f $m.size.code, $m.size.ro_data, $m.size.rw_data, $m.size.zi_data)
        if($m.size.code -ne $code -or $m.size.ro_data -ne $ro -or $m.size.rw_data -ne $rw -or $m.size.zi_data -ne $zi) {
            Write-Host '结果：尺寸与 reference manifest 不一致' -ForegroundColor Red
            $ok = $false
        }
    }
} else {
    Write-Host '未找到 reference hex：只验证了“能重建”，未做一致性对比' -ForegroundColor Yellow
}

if($Keep) {
    Write-Host "work dir kept: $work"
} else {
    Remove-Item $work -Recurse -Force -ErrorAction SilentlyContinue
}

if($ok) { exit 0 } else { exit 1 }
