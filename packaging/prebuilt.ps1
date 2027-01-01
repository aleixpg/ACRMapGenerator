<#
.SYNOPSIS
  The builder's tools, finished, for the Windows package (#98): with them 8 · Install needs PowerShell 7 only, no .NET SDK,
  Rust or C++ Build Tools. Made by .github/workflows/release.yml, put into _internal\prebuilt; the app copies them into the
  builder's work folder (src/acr_map_generator/install/prebuilt.py).

    <Out>\acr-ref\, acr-additive\, acr-play\, acr-textures\, codriver-voice\   one .exe each
    <Out>\dotnet\          the .NET runtime they run on, once for all: each .exe looks for it in ..\dotnet only
    <Out>\bin\             retoc.exe (from the commit below), acr-mappings.exe
    <Out>\LICENCES.txt     what is compiled into them (packaging/prebuilt_licences.py)

  Needs the .NET SDK 10, cargo with the MSVC toolchain, and Python (-Python). Never Oodle, mappings or game files: the
  tools get Oodle on the user's PC, as before; anything like it in <Out> stops this script.
#>
param([string]$Out = 'build\prebuilt', [string]$Work = 'build\prebuilt-work', [string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
# the commit builder\scripts\package.ps1 pins too (v0.1.5)
$RetocUrl = 'https://github.com/trumank/retoc'
$RetocCommit = '885a8dae740cb1ce1e41ff2e74f67f9f0c118237'

function Run([string]$exe) {
    & $exe @args | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$exe $($args[0]) failed ($LASTEXITCODE)" }
}

$Out, $Work = $Out, $Work | % { [IO.Path]::GetFullPath($_, $root) }
if (Test-Path $Python) { $Python = (Resolve-Path $Python).Path }   # a path, not a name on PATH
if (Test-Path $Out) { Remove-Item $Out -Recurse -Force }
New-Item -ItemType Directory -Force $Out, $Work, (Join-Path $Out 'bin') | Out-Null

# MSBuild takes environment variables as properties, and release.yml's VERSION may be a commit: not a version to it
Remove-Item env:VERSION -ErrorAction SilentlyContinue

# the SDK 10, also where a newer one is there too (GitHub's machines): dotnet takes the global.json of the folder it runs in
Set-Content (Join-Path $Work 'global.json') '{ "sdk": { "version": "10.0.100", "rollForward": "latestFeature" } }'
Push-Location $Work
$sdk = dotnet --version
if ($LASTEXITCODE -ne 0) { throw 'no .NET SDK 10' }
Write-Host ".NET SDK $sdk"

# .NET: published as Install does it on a PC with the SDK, but looking for the runtime beside them
$projects = [ordered]@{
    'acr-ref'        = 'builder\tools\acr-ref\AcrRef.csproj'
    'acr-additive'   = 'builder\tools\acr-additive\AcrAdditive.csproj'
    'acr-play'       = 'builder\tools\acr-play\AcrPlay.csproj'
    'acr-textures'   = 'builder\tools\acr-textures\AcrTextures.csproj'
    'codriver-voice' = 'tools\codriver-voice\codriver-voice.csproj'
}
foreach ($name in $projects.Keys) {
    Run dotnet publish (Join-Path $root $projects[$name]) -c Release -r win-x64 --self-contained false '-p:PublishSingleFile=true' `
        '-p:DebugType=embedded' '-p:AppHostDotNetSearch=AppRelative' '-p:AppHostRelativeDotNet=../dotnet' `
        --artifacts-path (Join-Path $Work $name) -o (Join-Path $Out $name) --nologo -v q
}

# the newest .NET 10 runtime of this SDK's own folder, with its licence
$dotnet = Split-Path (Get-Item (Get-Command dotnet).Source).FullName
$runtime = Get-ChildItem (Join-Path $dotnet 'shared\Microsoft.NETCore.App') -Directory -Filter '10.*' |
    ? Name -match '^\d+\.\d+\.\d+$' | Sort-Object { [version]$_.Name } | Select-Object -Last 1
if (-not $runtime) { throw "no .NET 10 runtime in $dotnet" }
$parts = @("shared\Microsoft.NETCore.App\$($runtime.Name)", "host\fxr\$($runtime.Name)")
foreach ($part in $parts) {
    $to = Join-Path $Out "dotnet\$part"
    New-Item -ItemType Directory -Force (Split-Path $to) | Out-Null
    Copy-Item (Join-Path $dotnet $part) $to -Recurse
}
Copy-Item (Join-Path $dotnet 'LICENSE.txt'), (Join-Path $dotnet 'ThirdPartyNotices.txt') (Join-Path $Out 'dotnet')

# Rust, with the C runtime inside: without it they need VCRUNTIME140.dll, which a PC without the C++ tools may not have
$env:RUSTFLAGS = '-C target-feature=+crt-static'
$env:CARGO_TARGET_DIR = Join-Path $Work 'target'
$retoc = Join-Path $Work 'retoc'
if (-not (Test-Path (Join-Path $retoc '.git'))) { Run git clone -q $RetocUrl $retoc }
Run git -C $retoc checkout -q $RetocCommit
Run cargo build --release --locked --manifest-path (Join-Path $retoc 'Cargo.toml') -p retoc_cli
$mappings = Join-Path $root 'builder\tools\acr-mappings\Cargo.toml'
Run cargo build --release --locked --manifest-path $mappings
foreach ($exe in 'retoc.exe', 'acr-mappings.exe') {
    $built = Join-Path $env:CARGO_TARGET_DIR "release\$exe"
    if ([Text.Encoding]::Latin1.GetString([IO.File]::ReadAllBytes($built)) -match '(?i)VCRUNTIME140') { throw "$exe needs VCRUNTIME140.dll" }
    Copy-Item $built (Join-Path $Out 'bin')
}

# the licences of what is in them
foreach ($m in @(@('retoc', (Join-Path $retoc 'Cargo.toml')), @('acr-mappings', $mappings))) {
    cargo metadata --format-version 1 --locked --filter-platform x86_64-pc-windows-msvc --manifest-path $m[1] |
        Set-Content (Join-Path $Work "$($m[0]).json") -Encoding utf8NoBOM
    if ($LASTEXITCODE -ne 0) { throw "cargo metadata failed for $($m[0])" }
}
$assets = $projects.Keys | % { Get-ChildItem (Join-Path $Work $_) -Recurse -Filter project.assets.json | % FullName }
Run $Python (Join-Path $PSScriptRoot 'prebuilt_licences.py') (Join-Path $Out 'LICENCES.txt') `
    --cargo (Join-Path $Work 'retoc.json') (Join-Path $Work 'acr-mappings.json') --nuget @assets

# what must never be in the package, and what must
$bad = Get-ChildItem $Out -Recurse -File | ? { $_.Name -match '^oo2|^oodle|\.(usmap|pak|utoc|ucas|uasset|uexp|umap|bank)$' }
if ($bad) { throw "not to be distributed: $($bad.FullName -join ', ')" }
foreach ($name in $projects.Keys) {
    $files = @(Get-ChildItem (Join-Path $Out $name) -File | % Name)
    if (($files -join ' ') -ne "$name.exe") { throw "${name}: one .exe expected, there is $($files -join ', ')" }
}
Pop-Location
Write-Host ('{0:N0} MB in {1}, .NET {2}' -f ((Get-ChildItem $Out -Recurse -File | Measure-Object Length -Sum).Sum / 1MB), $Out, $runtime.Name)
