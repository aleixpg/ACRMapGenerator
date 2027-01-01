<#
.SYNOPSIS
  Runs each of the package's finished tools (packaging/prebuilt.ps1) from a copy, as on a PC without the .NET runtime.
  A tool that starts prints its usage or its own error; one that does not start says that .NET is missing, or nothing.
#>
param([Parameter(Mandatory)][string]$Prebuilt)
$ErrorActionPreference = 'Stop'
$copy = Join-Path ([IO.Path]::GetTempPath()) "acrmg tools $PID"   # a space, as in many users' folders
Copy-Item $Prebuilt $copy -Recurse
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
Get-ChildItem env: | ? Name -like 'DOTNET_*' | % { Remove-Item "env:$($_.Name)" }
$failed = @()
function Try-Tool([string]$exe, [string]$expect) {
    $said = (& (Join-Path $copy $exe) @args 2>&1 | Out-String).Trim()
    $ok = $said -match $expect
    Write-Host "$(if ($ok) { 'ok  ' } else { 'FAIL' }) $exe ($LASTEXITCODE): $(($said -split "`n")[0])"
    if (-not $ok) { $script:failed += $exe }
}
try {
    Try-Tool 'acr-ref\acr-ref.exe' 'acr-ref'
    Try-Tool 'acr-additive\acr-additive.exe' 'acr-additive'
    Try-Tool 'acr-play\acr-play.exe' '^AcrMgX_reverse 3$' names AcrMgX_reverse_2
    Try-Tool 'acr-textures\acr-textures.exe' 'acr-textures'
    Try-Tool 'codriver-voice\codriver-voice.exe' 'codriver-voice'
    Try-Tool 'bin\retoc.exe' 'retoc' --version
    Try-Tool 'bin\acr-mappings.exe' 'acr-mappings' --version
    # with ..\dotnet away none may start: else it was another .NET that ran them above
    Rename-Item (Join-Path $copy 'dotnet') 'away'
    & (Join-Path $copy 'acr-play\acr-play.exe') names x 2>&1 | Out-Null
    if ($LASTEXITCODE -eq 0) { $failed += 'acr-play ran on another .NET' }
}
finally { Remove-Item $copy -Recurse -Force }
if ($failed) { throw "failed: $($failed -join ', ')" }
exit 0   # not the last tool's, which was to fail
