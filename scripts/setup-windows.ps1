<#
.SYNOPSIS
    Checks for what ACR Map Generator needs on Windows and installs what is missing.

.DESCRIPTION
    Checks, in this order: curl (or wget), git, the .NET 10 SDK, PowerShell 7, the Visual Studio C++ Build Tools (the
    linker Rust uses on Windows), Rust, Python 3.12 and uv. What is missing is downloaded with curl from the official
    source and installed:

      curl         curl.se Windows build, into %LOCALAPPDATA%\Programs\curl (only if neither curl.exe nor wget.exe
                   is found; Windows 10 1803 and later ship curl.exe)
      git          Git for Windows, latest release (GitHub)                       admin
      dotnet       .NET 10 SDK, official installer (aka.ms/dotnet/10.0)           admin
      pwsh         PowerShell 7, latest release (GitHub): the MSI if the release has one (admin), else the ZIP into
                   %LOCALAPPDATA%\Programs\PowerShell\7
      buildtools   Visual Studio 2022 Build Tools, C++ workload (aka.ms/vs)       admin
      rust         rustup-init (static.rust-lang.org), stable toolchain, per user
      python       Python 3.12.10 from python.org (the last 3.12 with a Windows installer), per user
      uv           uv, latest release (GitHub), into %USERPROFILE%\.local\bin

    Every download is checked before it runs: the SHA-256 GitHub or the project publishes, or the Authenticode
    signature of the installer. Installers marked admin ask for elevation (UAC) on their own; the rest install for the
    current user. Runs in Windows PowerShell 5.1, so it works before PowerShell 7 is installed.

.PARAMETER Check
    Only report what is installed and what is missing; install nothing. Exit code 1 if anything is missing.

.PARAMETER Yes
    Install what is missing without asking first.

.PARAMETER Skip
    Components to leave alone: curl, git, dotnet, pwsh, buildtools, rust, python, uv.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\setup-windows.ps1 -Check

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts\setup-windows.ps1 -Skip buildtools,rust
#>
[CmdletBinding()]
param(
    [switch]$Check,
    [switch]$Yes,
    [string[]]$Skip = @()
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest / Expand-Archive are far slower with the progress bar

$PythonVersion = '3.12.10'   # the last 3.12 release with Windows installers (later 3.12.x are source-only)

# --- environment -------------------------------------------------------------------------------------------------

# -Skip a,b arrives as one string "a,b" through powershell -File (and the .cmd wrapper): split it here.
$known = 'curl', 'git', 'dotnet', 'pwsh', 'buildtools', 'rust', 'python', 'uv'
$Skip = @($Skip | ForEach-Object { $_ -split ',' } | ForEach-Object { $_.Trim().ToLowerInvariant() } | Where-Object { $_ })
foreach ($s in $Skip) {
    if ($known -notcontains $s) { throw "Unknown component in -Skip: '$s' (known: $($known -join ', '))" }
}

$osArch = $env:PROCESSOR_ARCHITEW6432   # set when this is a 32-bit or emulated process
if (-not $osArch) { $osArch = $env:PROCESSOR_ARCHITECTURE }
switch ($osArch) {
    'AMD64' { $Arch = 'x64' }
    'ARM64' { $Arch = 'arm64' }
    default { throw "Unsupported processor architecture: $osArch (64-bit Windows on x64 or ARM64 is needed)" }
}

$IsAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
$RebootNeeded = $false
$Curl = $null
$Wget = $null
$WorkDir = $null

# --- helpers -----------------------------------------------------------------------------------------------------

function Find-Exe([string]$Name, [string[]]$Candidates = @()) {
    # The program on PATH, else the first candidate path that exists. Skips the Microsoft Store's python.exe stubs.
    $cmd = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue |
        Where-Object { $_.Source -notmatch '\\WindowsApps\\python[\d.]*\.exe$' } |
        Select-Object -First 1
    if ($cmd) { return $cmd.Source }
    foreach ($c in $Candidates) {
        if ($c -and (Test-Path -LiteralPath $c -PathType Leaf)) { return $c }
    }
    return $null
}

function Invoke-Quiet([string]$Exe, [string[]]$Arguments) {
    # Runs a console program; its stdout lines (trimmed) if it exits 0 with output, else $null.
    # (Collects the whole output first: cutting the pipeline short, e.g. Select-Object -First, loses the exit code.)
    $ErrorActionPreference = 'Continue'
    try { $out = @(& $Exe @Arguments 2>$null) } catch { return $null }
    if ($LASTEXITCODE -ne 0) { return $null }
    $lines = @($out | ForEach-Object { "$_".Trim() } | Where-Object { $_ })
    if ($lines.Count -eq 0) { return $null }
    return ,$lines
}

function Get-PersistentPath {
    # The PATH new terminals get: the machine's and the user's entries from the registry, expanded.
    $dirs = @()
    foreach ($scope in 'Machine', 'User') {
        $p = [Environment]::GetEnvironmentVariable('Path', $scope)
        if ($p) { $dirs += @($p -split ';' | Where-Object { $_ } | ForEach-Object { [Environment]::ExpandEnvironmentVariables($_).TrimEnd('\') }) }
    }
    return $dirs
}

function Test-OnPath([string]$Exe) {
    if ($Exe -match '\\WindowsApps\\') { return $true }   # app aliases: Windows puts them on PATH itself
    $dir = (Split-Path -Parent $Exe).TrimEnd('\')
    return [bool](Get-PersistentPath | Where-Object { $_ -ieq $dir })
}

function Update-SessionPath {
    # Adds the machine's and the user's PATH entries this session does not have yet (installers change the registry,
    # not this process), keeping what the session already had.
    $have = New-Object System.Collections.Generic.List[string]
    foreach ($d in ($env:Path -split ';')) { if ($d -and -not $have.Contains($d)) { $have.Add($d) } }
    foreach ($scope in 'Machine', 'User') {
        $p = [Environment]::GetEnvironmentVariable('Path', $scope)
        if (-not $p) { continue }
        foreach ($d in ($p -split ';')) {
            if ($d -and -not ($have | Where-Object { $_ -ieq $d })) { $have.Add($d) }
        }
    }
    $env:Path = $have -join ';'
}

function Send-EnvironmentChange {
    if (-not ('AcrMg.NativeEnv' -as [type])) {
        Add-Type -Namespace AcrMg -Name NativeEnv -MemberDefinition @'
[DllImport("user32.dll", SetLastError = true, CharSet = CharSet.Unicode)]
public static extern IntPtr SendMessageTimeout(IntPtr hWnd, uint Msg, UIntPtr wParam, string lParam,
    uint fuFlags, uint uTimeout, out UIntPtr lpdwResult);
'@
    }
    $result = [UIntPtr]::Zero
    # HWND_BROADCAST, WM_SETTINGCHANGE, SMTO_ABORTIFHUNG: new terminals opened from Explorer see the new PATH
    [void][AcrMg.NativeEnv]::SendMessageTimeout([IntPtr]0xffff, 0x1A, [UIntPtr]::Zero, 'Environment', 2, 5000, [ref]$result)
}

function Add-UserPath([string]$Dir) {
    # Appends $Dir to the user's PATH in the registry, keeping its %VARIABLES% unexpanded.
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Environment', $true)
    try {
        $raw = [string]$key.GetValue('Path', '', [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
        $parts = @($raw -split ';' | Where-Object { $_ })
        $expanded = @($parts | ForEach-Object { [Environment]::ExpandEnvironmentVariables($_).TrimEnd('\') })
        if ($expanded -notcontains $Dir.TrimEnd('\')) {
            $key.SetValue('Path', (($parts + $Dir) -join ';'), [Microsoft.Win32.RegistryValueKind]::ExpandString)
            Send-EnvironmentChange
        }
    } finally { $key.Close() }
    if (-not (($env:Path -split ';') | Where-Object { $_.TrimEnd('\') -ieq $Dir.TrimEnd('\') })) {
        $env:Path = "$env:Path;$Dir"
    }
}

function Invoke-Download([string]$Url, [string]$OutFile) {
    Write-Host "    downloading $Url"
    if ($script:Curl) {
        & $script:Curl --fail --location --retry 3 --silent --show-error --output $OutFile $Url
    } elseif ($script:Wget) {
        & $script:Wget --quiet --tries=3 --output-document=$OutFile $Url
    } else {
        throw 'No downloader: curl.exe and wget.exe were not found'
    }
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $OutFile)) { throw "Download failed: $Url" }
}

function Get-GitHubAsset([string]$Repo, [string]$Pattern) {
    # The latest (non-prerelease) release's first asset whose name matches $Pattern; $null if none.
    $json = Join-Path $script:WorkDir ("release-" + ($Repo -replace '/', '-') + '.json')
    if (-not (Test-Path -LiteralPath $json)) {
        Invoke-Download "https://api.github.com/repos/$Repo/releases/latest" $json
    }
    $release = Get-Content -LiteralPath $json -Raw -Encoding UTF8 | ConvertFrom-Json
    return $release.assets | Where-Object { $_.name -match $Pattern } | Select-Object -First 1
}

function Save-GitHubAsset($Asset) {
    $file = Join-Path $script:WorkDir $Asset.name
    Invoke-Download $Asset.browser_download_url $file
    $digest = $null
    if ($Asset.PSObject.Properties['digest']) { $digest = [string]$Asset.digest }
    if ($digest -match '^sha256:([0-9a-fA-F]{64})$') {
        Assert-Sha256 $file $Matches[1]
    } elseif ($file -match '\.(exe|msi)$') {
        Assert-Signed $file
    } else {
        throw "GitHub gives no SHA-256 for $($Asset.name) and it is not a signed installer; not using it"
    }
    return $file
}

function Assert-Sha256([string]$File, [string]$Expected) {
    $actual = (Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash
    if ($actual -ne $Expected.Trim().ToUpperInvariant()) {
        throw "SHA-256 mismatch for $(Split-Path -Leaf $File): expected $Expected, got $actual"
    }
    Write-Host "    SHA-256 ok"
}

function Assert-Signed([string]$File, [string]$Publisher) {
    $sig = Get-AuthenticodeSignature -FilePath $File
    if ($sig.Status -ne 'Valid') { throw "$(Split-Path -Leaf $File): Authenticode signature is $($sig.Status)" }
    $subject = $sig.SignerCertificate.Subject
    if ($Publisher -and $subject -notmatch [regex]::Escape("CN=$Publisher")) {
        throw "$(Split-Path -Leaf $File): signed by '$subject', expected '$Publisher'"
    }
    Write-Host "    signature ok ($($sig.SignerCertificate.GetNameInfo('SimpleName', $false)))"
}

function Invoke-Installer([string]$File, [string]$Arguments, [switch]$Admin) {
    # Runs an installer and waits for it. Admin: elevated through UAC unless this session already is.
    $params = @{ FilePath = $File; Wait = $true; PassThru = $true }
    if ($Arguments) { $params.ArgumentList = $Arguments }
    if ($Admin -and -not $script:IsAdmin) {
        Write-Host '    asking for administrator rights (UAC)...'
        $params.Verb = 'RunAs'
    } else {
        $params.NoNewWindow = $true
    }
    $proc = Start-Process @params
    switch ($proc.ExitCode) {
        0 { }
        { $_ -in 1641, 3010 } { $script:RebootNeeded = $true }
        default { throw "$(Split-Path -Leaf $File) exited with code $($proc.ExitCode)" }
    }
}

function Expand-Zip([string]$Zip, [string]$Destination) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [System.IO.Compression.ZipFile]::ExtractToDirectory($Zip, $Destination)
}

# --- detection: each returns @{ Found; Detail; Exe }; Exe is the program that must be on PATH ($null: none) -------

function Test-Curl {
    $script:Curl = Find-Exe 'curl.exe' @("$env:SystemRoot\System32\curl.exe", "$env:LOCALAPPDATA\Programs\curl\bin\curl.exe")
    $script:Wget = Find-Exe 'wget.exe'
    if ($script:Curl) {
        $v = Invoke-Quiet $script:Curl @('--version')
        $detail = 'curl'
        if ($v) { $detail = ($v[0] -split ' ')[0..1] -join ' ' }
        return @{ Found = $true; Detail = $detail; Exe = $script:Curl }
    }
    if ($script:Wget) { return @{ Found = $true; Detail = 'wget'; Exe = $script:Wget } }
    return @{ Found = $false; Detail = 'neither curl.exe nor wget.exe found' }
}

function Test-Git {
    $exe = Find-Exe 'git' @("$env:ProgramFiles\Git\cmd\git.exe")
    if (-not $exe) { return @{ Found = $false; Detail = 'not found' } }
    $v = Invoke-Quiet $exe @('--version')
    if (-not $v) { return @{ Found = $false; Detail = "$exe does not run" } }
    return @{ Found = $true; Detail = $v[0]; Exe = $exe }
}

function Test-Dotnet {
    $exe = Find-Exe 'dotnet' @("$env:ProgramFiles\dotnet\dotnet.exe")
    if (-not $exe) { return @{ Found = $false; Detail = 'dotnet not found' } }
    $sdks = @(Invoke-Quiet $exe @('--list-sdks') | Where-Object { $_ -match '^10\.' })
    if ($sdks.Count -eq 0) { return @{ Found = $false; Detail = 'dotnet found, but no 10.x SDK' } }
    return @{ Found = $true; Detail = 'SDK ' + (($sdks | ForEach-Object { ($_ -split ' ')[0] }) -join ', '); Exe = $exe }
}

function Test-Pwsh {
    # Also finds PowerShell from the Microsoft Store (an app alias under WindowsApps), which is a real install.
    $exe = Find-Exe 'pwsh' @("$env:ProgramFiles\PowerShell\7\pwsh.exe", "$env:LOCALAPPDATA\Programs\PowerShell\7\pwsh.exe")
    if (-not $exe) { return @{ Found = $false; Detail = 'not found' } }
    $v = Invoke-Quiet $exe @('-NoProfile', '-NoLogo', '-NonInteractive', '-Command', '$PSVersionTable.PSVersion.ToString()')
    if (-not $v) { return @{ Found = $false; Detail = "$exe does not run" } }
    $major = 0
    [void][int]::TryParse(($v[0] -split '\.')[0], [ref]$major)
    if ($major -lt 7) { return @{ Found = $false; Detail = "pwsh $($v[0]) is older than 7" } }
    return @{ Found = $true; Detail = "PowerShell $($v[0])"; Exe = $exe }
}

function Get-VsWhere { Find-Exe 'vswhere.exe' @("${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe") }

function Test-BuildTools {
    $vswhere = Get-VsWhere
    if (-not $vswhere) { return @{ Found = $false; Detail = 'no Visual Studio installation' } }
    $component = 'Microsoft.VisualStudio.Component.VC.Tools.x86.x64'
    if ($script:Arch -eq 'arm64') { $component = 'Microsoft.VisualStudio.Component.VC.Tools.ARM64' }
    $path = Invoke-Quiet $vswhere @('-products', '*', '-requires', $component, '-latest', '-property', 'installationPath')
    if (-not $path) { return @{ Found = $false; Detail = 'Visual Studio found, but not its C++ tools' } }
    return @{ Found = $true; Detail = $path[0] }
}

function Get-CargoHome { if ($env:CARGO_HOME) { $env:CARGO_HOME } else { Join-Path $env:USERPROFILE '.cargo' } }

function Test-Rust {
    $exe = Find-Exe 'cargo' @((Join-Path (Get-CargoHome) 'bin\cargo.exe'))
    if (-not $exe) { return @{ Found = $false; Detail = 'cargo not found' } }
    $v = Invoke-Quiet $exe @('--version')
    if (-not $v) { return @{ Found = $false; Detail = 'cargo found, but it does not run (no default toolchain?)' } }
    return @{ Found = $true; Detail = $v[0]; Exe = $exe }
}

function Test-Python {
    # uv finds Python through the registry (PEP 514), like the py launcher, so PATH does not matter here.
    $probe = @('-c', 'import sys; print(sys.version.split()[0])')
    $py = Find-Exe 'py' @("$env:LOCALAPPDATA\Programs\Python\Launcher\py.exe", "$env:SystemRoot\py.exe")
    if ($py) {
        $v = Invoke-Quiet $py (@('-3.12') + $probe)
        if ($v -and $v[0] -match '^3\.12') { return @{ Found = $true; Detail = "Python $($v[0]) (py -3.12)" } }
    }
    foreach ($exe in @("$env:LOCALAPPDATA\Programs\Python\Python312\python.exe", "$env:ProgramFiles\Python312\python.exe",
                       (Find-Exe 'python3.12'), (Find-Exe 'python'))) {
        if (-not $exe) { continue }
        $v = Invoke-Quiet $exe $probe
        if ($v -and $v[0] -match '^3\.12') { return @{ Found = $true; Detail = "Python $($v[0]) ($exe)" } }
    }
    return @{ Found = $false; Detail = 'no Python 3.12' }
}

function Get-UvDir { Join-Path $env:USERPROFILE '.local\bin' }

function Test-Uv {
    $candidates = @(
        $(if ($env:UV_INSTALL_DIR) { Join-Path $env:UV_INSTALL_DIR 'uv.exe' }),
        $(if ($env:XDG_BIN_HOME) { Join-Path $env:XDG_BIN_HOME 'uv.exe' }),
        (Join-Path (Get-UvDir) 'uv.exe'),
        (Join-Path (Get-CargoHome) 'bin\uv.exe'),
        "$env:LOCALAPPDATA\Microsoft\WinGet\Links\uv.exe",
        "$env:APPDATA\Python\Python312\Scripts\uv.exe",           # pip install --user uv
        "$env:LOCALAPPDATA\Programs\Python\Python312\Scripts\uv.exe",
        "$env:ProgramFiles\Python312\Scripts\uv.exe"
    )
    $exe = Find-Exe 'uv' $candidates
    if (-not $exe) { return @{ Found = $false; Detail = 'not found' } }
    $v = Invoke-Quiet $exe @('--version')
    if (-not $v) { return @{ Found = $false; Detail = "$exe does not run" } }
    return @{ Found = $true; Detail = $v[0]; Exe = $exe }
}

# --- installation ------------------------------------------------------------------------------------------------

function Install-Curl {
    # Only reached when neither curl.exe nor wget.exe exists: fetch curl itself with Invoke-WebRequest.
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $flavour = 'win64-mingw'
    if ($script:Arch -eq 'arm64') { $flavour = 'win64a-mingw' }
    $url = "https://curl.se/windows/latest.cgi?p=$flavour.zip"
    $zip = Join-Path $script:WorkDir 'curl.zip'
    Write-Host "    downloading $url"
    Invoke-WebRequest -UseBasicParsing -Uri $url -OutFile $zip
    $unpacked = Join-Path $script:WorkDir 'curl'
    Expand-Zip $zip $unpacked
    $exe = Get-ChildItem -LiteralPath $unpacked -Recurse -Filter 'curl.exe' | Select-Object -First 1
    if (-not $exe) { throw 'curl.exe not found in the downloaded archive' }
    $dest = Join-Path $env:LOCALAPPDATA 'Programs\curl\bin'
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    Copy-Item -Path (Join-Path $exe.DirectoryName '*') -Destination $dest -Recurse -Force
    Add-UserPath $dest
}

function Install-Git {
    $pattern = '^Git-[\d.]+-64-bit\.exe$'
    if ($script:Arch -eq 'arm64') { $pattern = '^Git-[\d.]+-arm64\.exe$' }
    $asset = Get-GitHubAsset 'git-for-windows/git' $pattern
    if (-not $asset) { throw 'No Git for Windows installer in the latest release' }
    $file = Save-GitHubAsset $asset
    Invoke-Installer $file '/VERYSILENT /NORESTART /NOCANCEL /SP- /SUPPRESSMSGBOXES /CLOSEAPPLICATIONS' -Admin
}

function Install-Dotnet {
    $file = Join-Path $script:WorkDir "dotnet-sdk-10-win-$($script:Arch).exe"
    Invoke-Download "https://aka.ms/dotnet/10.0/dotnet-sdk-win-$($script:Arch).exe" $file
    Assert-Signed $file 'Microsoft Corporation'
    Invoke-Installer $file '/install /quiet /norestart' -Admin
}

function Install-Pwsh {
    $msi = Get-GitHubAsset 'PowerShell/PowerShell' "^PowerShell-[\d.]+-win-$($script:Arch)\.msi$"
    if ($msi) {
        $file = Save-GitHubAsset $msi
        Assert-Signed $file 'Microsoft Corporation'
        Invoke-Installer 'msiexec.exe' "/i `"$file`" /qn /norestart ADD_PATH=1 USE_MU=1 ENABLE_MU=1" -Admin
        return
    }
    # Recent releases ship no MSI: unpack the ZIP for the current user.
    $zip = Get-GitHubAsset 'PowerShell/PowerShell' "^PowerShell-[\d.]+-win-$($script:Arch)\.zip$"
    if (-not $zip) { throw 'No PowerShell 7 MSI or ZIP for this architecture in the latest release' }
    $file = Save-GitHubAsset $zip
    $dest = Join-Path $env:LOCALAPPDATA 'Programs\PowerShell\7'
    if (Test-Path -LiteralPath $dest) { Remove-Item -LiteralPath $dest -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    Expand-Zip $file $dest
    Assert-Signed (Join-Path $dest 'pwsh.exe') 'Microsoft Corporation'
    Add-UserPath $dest
}

function Install-BuildTools {
    $file = Join-Path $script:WorkDir 'vs_BuildTools.exe'
    Invoke-Download 'https://aka.ms/vs/17/release/vs_BuildTools.exe' $file
    Assert-Signed $file 'Microsoft Corporation'
    $vsArgs = '--quiet --wait --norestart --nocache --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended'
    if ($script:Arch -eq 'arm64') { $vsArgs += ' --add Microsoft.VisualStudio.Component.VC.Tools.ARM64' }
    Write-Host '    installing the C++ build tools (a few GB; this takes a while)...'
    Invoke-Installer $file $vsArgs -Admin
}

function Install-Rust {
    $triple = 'x86_64-pc-windows-msvc'
    if ($script:Arch -eq 'arm64') { $triple = 'aarch64-pc-windows-msvc' }
    $base = "https://static.rust-lang.org/rustup/dist/$triple/rustup-init.exe"
    $file = Join-Path $script:WorkDir 'rustup-init.exe'
    $sum = Join-Path $script:WorkDir 'rustup-init.exe.sha256'
    Invoke-Download $base $file
    Invoke-Download "$base.sha256" $sum
    Assert-Sha256 $file ((Get-Content -LiteralPath $sum -Raw).Trim() -split '\s+')[0]
    & $file -y --default-toolchain stable --profile minimal
    if ($LASTEXITCODE -ne 0) { throw "rustup-init exited with code $LASTEXITCODE" }
    Add-UserPath (Join-Path (Get-CargoHome) 'bin')
}

function Install-Python {
    $suffix = 'amd64'
    if ($script:Arch -eq 'arm64') { $suffix = 'arm64' }
    $name = "python-$PythonVersion-$suffix.exe"
    $file = Join-Path $script:WorkDir $name
    Invoke-Download "https://www.python.org/ftp/python/$PythonVersion/$name" $file
    Assert-Signed $file 'Python Software Foundation'
    Invoke-Installer $file 'InstallAllUsers=0 PrependPath=1 Include_launcher=1 InstallLauncherAllUsers=0 Include_test=0 /quiet'
}

function Install-Uv {
    $triple = 'x86_64-pc-windows-msvc'
    if ($script:Arch -eq 'arm64') { $triple = 'aarch64-pc-windows-msvc' }
    $asset = Get-GitHubAsset 'astral-sh/uv' "^uv-$triple\.zip$"
    if (-not $asset) { throw "No uv build for $triple in the latest release" }
    $file = Save-GitHubAsset $asset
    $unpacked = Join-Path $script:WorkDir 'uv'
    Expand-Zip $file $unpacked
    $dest = Get-UvDir
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    Get-ChildItem -LiteralPath $unpacked -Recurse -Filter '*.exe' | Copy-Item -Destination $dest -Force
    Add-UserPath $dest
}

# --- main --------------------------------------------------------------------------------------------------------

$components = @(
    @{ Name = 'curl';       Label = 'curl / wget';            Test = 'Test-Curl';       Install = 'Install-Curl';       Admin = $false },
    @{ Name = 'git';        Label = 'git';                    Test = 'Test-Git';        Install = 'Install-Git';        Admin = $true },
    @{ Name = 'dotnet';     Label = '.NET 10 SDK';            Test = 'Test-Dotnet';     Install = 'Install-Dotnet';     Admin = $true },
    @{ Name = 'pwsh';       Label = 'PowerShell 7';           Test = 'Test-Pwsh';       Install = 'Install-Pwsh';       Admin = $false },
    @{ Name = 'buildtools'; Label = 'C++ Build Tools (Rust)'; Test = 'Test-BuildTools'; Install = 'Install-BuildTools'; Admin = $true },
    @{ Name = 'rust';       Label = 'Rust (rustup, cargo)';   Test = 'Test-Rust';       Install = 'Install-Rust';       Admin = $false },
    @{ Name = 'python';     Label = 'Python 3.12';            Test = 'Test-Python';     Install = 'Install-Python';     Admin = $false },
    @{ Name = 'uv';         Label = 'uv';                     Test = 'Test-Uv';         Install = 'Install-Uv';         Admin = $false }
)

function Write-Status($Component, $Result, [bool]$OffPath) {
    $mark = '[missing] '; $color = 'Yellow'
    if ($Result.Found) { $mark = '[ok]      '; $color = 'Green' }
    if ($OffPath) { $mark = '[off PATH]'; $color = 'Yellow' }
    if ($Skip -contains $Component.Name -and ($OffPath -or -not $Result.Found)) { $mark = '[skipped] '; $color = 'DarkGray' }
    $detail = $Result.Detail
    if ($OffPath) { $detail = "$detail - $($Result.Exe) is not on PATH" }
    Write-Host ('  {0} {1,-24} {2}' -f $mark, $Component.Label, $detail) -ForegroundColor $color
}

Write-Host "ACR Map Generator - Windows dependencies ($Arch$(if ($IsAdmin) { ', administrator' }))"
Write-Host ''
Update-SessionPath
$missing = @()
$pathFixes = @()   # installed, but its folder is not on the PATH new terminals get
foreach ($c in $components) {
    $r = & $c.Test
    $offPath = [bool]($r.Found -and $r.Exe -and -not (Test-OnPath $r.Exe))
    Write-Status $c $r $offPath
    if ($Skip -contains $c.Name) { continue }
    if (-not $r.Found) { $missing += $c }
    elseif ($offPath) { $pathFixes += @{ Component = $c; Dir = (Split-Path -Parent $r.Exe) } }
}
Write-Host ''

if ($missing.Count -eq 0 -and $pathFixes.Count -eq 0) {
    Write-Host 'Everything is installed.' -ForegroundColor Green
    exit 0
}
if ($Check) {
    if ($missing.Count -gt 0) { Write-Host "Missing: $(($missing | ForEach-Object { $_.Name }) -join ', ')." }
    if ($pathFixes.Count -gt 0) { Write-Host "Not on PATH: $(($pathFixes | ForEach-Object { $_.Component.Name }) -join ', ')." }
    Write-Host 'Run without -Check to fix.'
    exit 1
}

Write-Host 'To do:'
foreach ($f in $pathFixes) { Write-Host "  - add $($f.Dir) to your PATH ($($f.Component.Label))" }
foreach ($c in $missing) {
    $note = ''
    if ($c.Admin -and -not $IsAdmin) { $note = ' (asks for administrator rights)' }
    Write-Host "  - install $($c.Label)$note"
}
if (-not $Yes) {
    $answer = Read-Host 'Go ahead? [Y/n]'
    if ($answer -and $answer -notmatch '^(y|yes|s|si)$') { Write-Host 'Nothing changed.'; exit 1 }
}

foreach ($f in $pathFixes) {
    Add-UserPath $f.Dir
    Write-Host "Added $($f.Dir) to your PATH." -ForegroundColor Green
}

$failed = @()
if ($missing.Count -gt 0) {
    $WorkDir = Join-Path ([IO.Path]::GetTempPath()) ('acrmg-setup-' + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $WorkDir | Out-Null
    try {
        foreach ($c in $missing) {
            Write-Host ''
            Write-Host "==> $($c.Label)" -ForegroundColor Cyan
            try {
                & $c.Install
                Update-SessionPath
                $r = & $c.Test
                if (-not $r.Found) { throw "installed, but still not found: $($r.Detail)" }
                Write-Host "    done: $($r.Detail)" -ForegroundColor Green
            } catch {
                Write-Host "    failed: $($_.Exception.Message)" -ForegroundColor Red
                $failed += $c
                if ($c.Name -eq 'curl') { Write-Host '    (nothing else can be downloaded without curl or wget)'; break }
            }
        }
    } finally {
        Remove-Item -LiteralPath $WorkDir -Recurse -Force -ErrorAction SilentlyContinue
    }
}

Write-Host ''
if ($failed.Count -gt 0) {
    Write-Host "Not installed: $(($failed | ForEach-Object { $_.Name }) -join ', ')" -ForegroundColor Red
} else {
    Write-Host 'Done.' -ForegroundColor Green
}
Write-Host 'Open a new terminal so it picks up the new PATH.'
if ($RebootNeeded) { Write-Host 'An installer asked for a restart of Windows to finish.' -ForegroundColor Yellow }
if ($failed.Count -gt 0) { exit 1 }
exit 0
