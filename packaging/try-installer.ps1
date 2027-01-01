<#
.SYNOPSIS
  Installs the app with its setup.exe, opens a project in it as a double click does, tries its window
  (packaging/try-window.mjs, with Node) and uninstalls it. For a machine to throw away (.github/workflows/release.yml):
  it installs for the current user, in the place of the version there, and needs administrator rights.
  The window's picture and what failed are left in -Out.
#>
param([Parameter(Mandatory)][string]$Setup, [Parameter(Mandatory)][string]$Project, [string]$Out = 'build\try-installer')
$ErrorActionPreference = 'Stop'
$port = 9222
$app = "$env:LOCALAPPDATA\Programs\ACR Map Generator"
$key = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Uninstall\ACRMapGenerator'
$link = "$env:APPDATA\Microsoft\Windows\Start Menu\Programs\ACR Map Generator.lnk"
New-Item -ItemType Directory -Force $Out | Out-Null

function Assert([string]$what, $ok) {
    Write-Host "$(if ($ok) { 'ok  ' } else { 'FAIL' }) $what"
    if (-not $ok) { throw $what }
}
function Wait-Until([int]$seconds, [scriptblock]$ask) {
    $end = (Get-Date).AddSeconds($seconds)
    while (-not (& $ask)) { if ((Get-Date) -gt $end) { return $false }; Start-Sleep -Milliseconds 250 }
    $true
}

$p = Start-Process $Setup '/S' -PassThru
Assert 'the setup ends' ($p.WaitForExit(300000))
Assert "the setup succeeds ($($p.ExitCode))" ($p.ExitCode -eq 0)
Assert 'the programs are there' ((Test-Path "$app\ACRMapGenerator.exe") -and (Test-Path "$app\acr-map-generator.exe"))
Assert 'the Start menu has it' (Test-Path $link)
Assert "Windows' apps list has it" ((Get-ItemProperty $key).InstallLocation -eq $app)

# WebView2's own policy: the app is the one installed, unchanged. It does not take the port from
# WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS on GitHub's machines.
$policy = 'HKLM:\SOFTWARE\Policies\Microsoft\Edge\WebView2\AdditionalBrowserArguments'
New-Item $policy -Force | Out-Null
Set-ItemProperty $policy 'ACRMapGenerator.exe' "--remote-debugging-port=$port"
$env:ACRMG_HOME = Join-Path ([IO.Path]::GetTempPath()) "acrmg window $PID"
try {
    Start-Process (Resolve-Path $Project).Path
    Assert 'a project file opens the app' (Wait-Until 60 { Get-Process ACRMapGenerator -ErrorAction SilentlyContinue })
    node (Join-Path $PSScriptRoot 'try-window.mjs') $port (Join-Path $Out 'window.png')
    Assert 'the window works' ($LASTEXITCODE -eq 0)
    Get-Process ACRMapGenerator | % { [void]$_.CloseMainWindow() }   # as its X does
    Assert 'the app closes' (Wait-Until 30 { -not (Get-Process ACRMapGenerator -ErrorAction SilentlyContinue) })
}
finally {
    Remove-ItemProperty $policy 'ACRMapGenerator.exe'
    Remove-Item env:ACRMG_HOME
    Get-Process ACRMapGenerator -ErrorAction SilentlyContinue | Stop-Process -Force
}

# the uninstaller goes on from a copy of itself: its end is the folder's
Start-Process "$app\Uninstall.exe" '/S'
Assert 'uninstalling leaves nothing of the app' (Wait-Until 120 { -not ((Test-Path $app) -or (Test-Path $key) -or (Test-Path $link)) })
exit 0
