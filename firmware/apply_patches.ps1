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

$patches = Get-ChildItem (Join-Path $PSScriptRoot 'patches') -Filter '*.patch' | Sort-Object Name
if($patches.Count -eq 0) {
    throw "no patch files under firmware/patches"
}

foreach($p in $patches) {
    Write-Host ("applying {0} ..." -f $p.Name) -NoNewline
    git -C $SourceDir -c core.autocrlf=false apply --whitespace=nowarn $p.FullName
    if($LASTEXITCODE -ne 0) {
        throw " failed"
    }
    Write-Host ' ok'
}

Write-Host "all patches applied to $SourceDir"
