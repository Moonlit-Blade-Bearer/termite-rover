<#
.SYNOPSIS
    Apply firmware/patches/*.patch to the vendor source tree in order.

.DESCRIPTION
    The vendor sources use CRLF and the patches keep CRLF. On Windows with
    core.autocrlf=true, a plain `git apply` adds an extra CR to every added
    line (\r\r\n), so this script forces core.autocrlf=false.

.EXAMPLE
    .\apply_patches.ps1
    .\apply_patches.ps1 -SourceDir D:\tmp\RosRobotControllerM4-armclang
#>
param(
    [string]$SourceDir = (Join-Path $PSScriptRoot 'rrc-m4-src')
)

$ErrorActionPreference = 'Stop'

if(-not (Test-Path $SourceDir)) {
    throw "source dir not found: $SourceDir (extract the vendor rar first, see README)"
}

$sourceFull = (Resolve-Path $SourceDir).Path

# 如果目标目录在某个 git 仓库里，直接 `git -C <subdir> apply` 会按仓库前缀
# 解释补丁路径，结果每个文件都 "Skipped patch"（退出码仍是 0）。
# 这种情况改成从仓库根目录执行，并加 --directory=<相对路径>。
$applyRoot = $sourceFull
$dirArgs = @()
try {
    $repoRoot = (git -C $sourceFull rev-parse --show-toplevel 2>$null | Out-String).Trim()
} catch {
    $repoRoot = ''
}
if($repoRoot -and (Test-Path $repoRoot)) {
    $repoFull = (Resolve-Path $repoRoot).Path.TrimEnd('\', '/')
    if($sourceFull.StartsWith($repoFull, [StringComparison]::OrdinalIgnoreCase)) {
        $rel = $sourceFull.Substring($repoFull.Length).TrimStart('\', '/')
        if($rel) {
            $applyRoot = $repoFull
            $dirArgs = @("--directory=$($rel.Replace('\', '/'))")
        }
    }
}

$patches = Get-ChildItem (Join-Path $PSScriptRoot 'patches') -Filter '*.patch' | Sort-Object Name
if($patches.Count -eq 0) {
    throw "no patch files under firmware/patches"
}


foreach($p in $patches) {
    Write-Host ("applying {0} ..." -f $p.Name) -NoNewline
    $previousEap = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & git -C $applyRoot -c core.autocrlf=false apply --verbose --whitespace=nowarn @dirArgs $p.FullName 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $previousEap
    }
    $text = ($out | Out-String)
    if($code -ne 0 -or $text -match 'Skipped patch') {
        Write-Host ''
        Write-Host $text
        throw " failed"
    }
    Write-Host ' ok'
}

Write-Host "all patches applied to $SourceDir"
