<#
fork extension: this prefix's own stages in what is already installed, for install-ir-stages.ps1 (dot-sourced). A tool that
sorts the player's mods (AcrLauncher) merges our menu tables into its own, and moves our files to folders in ~mods
(docs/other-mods.md). Uses the caller's $Prefix, $mods, $tool, $root and Run.
#>

# The levels in the other mods' containers (Add-OtherLevels fills it): one under our content root is not ours when it is here.
$OtherLevels = [Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)

# list: what `retoc list --path` says of a container that is not ours
function Add-OtherLevels([string[]]$list) {
    foreach ($l in $list) {
        if ($l -match '/acr/Content/(\S+/Stages/\S+)\.umap\s*$' -and $l -notmatch '/_Generated_/') { [void]$OtherLevels.Add("/Game/$($Matches[1])") }
    }
}

# Whether a level (/Game/<Root>/...) is of a stage of ours
function Test-OwnLevel([string]$level, [string[]]$roots) {
    return $level.Split('/')[2] -in $roots -and -not $OtherLevels.Contains($level)
}

# The rows of an earlier install of ours out of the tables in $base, or the registry would add them twice (acr-additive
# OwnRows.cs). A stage of another mod under the same root stays.
function Remove-OwnRows([string]$base, [string[]]$roots) {
    # a tool built by an earlier version, when no stage was built since: built again, unless the app comes with the tools
    if (-not $env:ACRXS_TOOLS_READY -and -not ((& $tool --help) -match 'strip-rows')) {
        Run dotnet publish (Join-Path $root 'tools\acr-additive\AcrAdditive.csproj') -c Release -o (Split-Path $tool) --nologo -v q
    }
    $keep = @($OtherLevels | ? { $_.Split('/')[2] -in $roots } | % { '--keep-level'; $_ })
    Run $tool strip-rows --legacy $base @($roots | % { '--root'; "/Game/$_" }) @keep
}

# This prefix's files out of ~mods, and out of its folders the ones moved there: a registry left in one would have the same
# name and order as the new one. In a folder only the registries and the stages of these ids. Returns how many.
function Remove-OwnFiles([string[]]$ids) {
    $own = "^${Prefix}_(registry(_\d+)?|s_($(($ids | % { [regex]::Escape($_) }) -join '|')))_P\."
    $files = @(Get-ChildItem $mods -Recurse -File -Filter "${Prefix}_*" -ErrorAction SilentlyContinue)
    $top = (Get-Item $mods -ErrorAction SilentlyContinue).FullName
    $moved = @($files | ? { $_.DirectoryName -ne $top -and $_.Name -match $own })
    $files = @($files | ? { $_.DirectoryName -eq $top }) + $moved
    $files | Remove-Item -Force
    if ($moved) { Write-Host "removed $($moved.Count) file(s) of an earlier install from $(@($moved | % DirectoryName | Sort-Object -Unique) -join ', ')" }
    return $files.Count
}
