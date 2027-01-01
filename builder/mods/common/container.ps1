# fork extension. A stage's container, packed by retoc. Dot-source after Run is defined.

# Packs $Mod as $Name (.utoc, .ucas, .pak) into $Dist. It is written in $Scratch, on the same drive, and takes the place
# of the one before only when it is whole: a build stopped here, or a full disk, leaves the one before, and never a part
# of a container under the name the install looks for.
function Build-Container([string]$Retoc, [string]$Mod, [string]$Dist, [string]$Name, [string]$Scratch) {
    Remove-Item -Recurse -Force $Scratch -ErrorAction SilentlyContinue   # of a build that was stopped
    New-Item -ItemType Directory -Force $Scratch | Out-Null
    try {
        Run $Retoc to-zen --version UE5_6 $Mod (Join-Path $Scratch "$Name.utoc")
        foreach ($ext in '.utoc', '.ucas', '.pak') {
            $f = Get-Item (Join-Path $Scratch "$Name$ext") -ErrorAction SilentlyContinue
            if (-not $f -or $f.Length -eq 0) { throw "retoc wrote no whole container: $Name$ext is missing or empty" }
        }
        # all of the old one goes before any of the new one comes, so the files there are never of two builds. The .ucas
        # first: it is the one the game keeps open, and a delete that fails then leaves the old one whole.
        Get-ChildItem $Dist -File -Filter "$Name.*" | Sort-Object { $_.Extension -ne '.ucas' } | Remove-Item -Force
        Get-ChildItem $Scratch -File | Move-Item -Destination $Dist
    }
    finally { Remove-Item -Recurse -Force $Scratch -ErrorAction SilentlyContinue }
}
