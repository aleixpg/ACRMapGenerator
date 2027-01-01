<#
  Extraction of the game's files that stops when a file is missing (dot-source this file; fork extension, #741).

  retoc ends with exit code 0 when files failed, and does not say why ("Extracted 1 (6 failed)").
#>

# the Oodle library retoc downloads beside itself on its first run; it takes no other (the hash is in retoc.exe)
$script:RetocOodle = 'oo2core_9_win64.dll'
$script:RetocOodleHash = '6F5D41A7892EA6B2DB420F2458DAD2F84A63901C9A93CE9497337B16C195F457'

# 'ok', 'missing' or 'damaged'
function Get-RetocOodleState([string]$Retoc) {
    $dll = Join-Path (Split-Path $Retoc) $script:RetocOodle
    if (-not (Test-Path -LiteralPath $dll -PathType Leaf)) { return 'missing' }
    $hash = try { (Get-FileHash -LiteralPath $dll -Algorithm SHA256).Hash } catch { '' }   # one that cannot be read
    if ($hash -eq $script:RetocOodleHash) { 'ok' } else { 'damaged' }
}

# Extracts what the filters name from <Paks> into <Legacy>. <Missing> is a script block that gives what is still needed
# there: with anything left the build stops here, and says what may be wrong. A damaged Oodle library is put aside and
# the extraction is tried once more. Gives $true when retoc wrote all it found, $false when only files that were not
# asked for by name failed: the folder is then used, but not stamped as whole.
function Expand-Vanilla([string]$Retoc, [string]$Paks, [string]$Legacy, [string[]]$Filters, [scriptblock]$Missing) {
    $options = @($Filters | % { '--filter'; $_ })
    foreach ($try in 1, 2) {
        $failed = 0
        & $Retoc to-legacy --version UE5_6 --no-shaders @options $Paks $Legacy 2>&1 | % {
            if ("$_" -match '\((\d+) failed\)') { $failed = [int]$Matches[1] }
            $_
        } | Out-Host
        if ($LASTEXITCODE -ne 0) { throw "$Retoc failed ($LASTEXITCODE)$(Get-ExitHint $Retoc $LASTEXITCODE)" }
        $left = @(& $Missing)
        if (-not $left) {
            if (-not $failed) { return $true }
            Write-Warning "$failed of the game's files could not be extracted. The build goes on: none of them is one it looks for by name."
            Remove-Item -LiteralPath (Join-Path $Legacy '.source.json') -ErrorAction SilentlyContinue
            return $false
        }
        Remove-Item -LiteralPath (Join-Path $Legacy '.source.json') -ErrorAction SilentlyContinue   # not whole: next time from the start
        $state = Get-RetocOodleState $Retoc
        if ($try -eq 2 -or $state -ne 'damaged') { break }
        $dll = Join-Path (Split-Path $Retoc) $script:RetocOodle
        Write-Warning "retoc's Oodle library is damaged. It is put aside and downloaded again: $dll"
        try { Move-Item -LiteralPath $dll "$dll.kept" -Force } catch { Write-Warning "could not move it: $_"; break }
    }
    $dll = Join-Path (Split-Path $Retoc) $script:RetocOodle
    $hints = @(switch ($state) {
            'missing' { "retoc's Oodle library is not there. retoc downloads it: try again with the internet on, and see that no antivirus removes it: $dll" }
            'damaged' { "retoc's Oodle library is damaged. Delete it and try again with the internet on: $dll" }
        })
    $free = try { [IO.DriveInfo]::new([IO.Path]::GetPathRoot([IO.Path]::GetFullPath($Legacy))).AvailableFreeSpace } catch { $null }
    if ($null -ne $free) { $hints += "free space on the drive of the work folder: $([Math]::Round($free / 1GB, 1)) GB" }
    $hints += "an antivirus, or Windows' controlled folder access, may keep files from being written to $Legacy"
    $hints += "the game's own files may be damaged: in Steam, Properties > Installed Files > Verify integrity of game files"
    # printed line by line: PowerShell shows a thrown text as one paragraph
    Write-Host "could not be extracted:`n  $($left -join "`n  ")`nWhat to look at:`n  - $($hints -join "`n  - ")"
    throw "$($left.Count) of the game's files could not be extracted (the list and what to look at are above)"
}
