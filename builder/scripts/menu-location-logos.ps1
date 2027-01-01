<#
.SYNOPSIS
  Draws the rally-plate logo (485x218 PNG, transparent) of every new location whose spec has Location.GenLogo:
  the round banner of the location's Location.LogoStyle (assets/rally-plate/banner-round-<style>.png, 800x352, default
  charcoal-gold; an unknown style is warned about and gets the default) with "RALLY" over the location name in white Barlow
  Bold (SIL OFL 1.1, assets/rally-plate/OFL.txt) over a soft shadow (scripts/rally-plate-text.ps1), scaled into the logo. A name wider than the banner's slot is squeezed
  horizontally, never made smaller; below 80% a warning suggests an own logo. No third-party marks.
  Read by `acr-additive menu-locations --logo-dir` (docs/menu-images.md). The launcher does the same in tools/launcher/Logos.cs.
#>
param(
    [Parameter(Mandatory)][string[]]$Specs,     # stage spec files or directories (also one ';'-separated string, for pwsh -File)
    [Parameter(Mandatory)][string]$Out
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\mods\common\english.ps1')
Add-Type -AssemblyName System.Drawing
New-Item -ItemType Directory -Force $Out | Out-Null
$assets = Join-Path $PSScriptRoot '..\assets\rally-plate'

$DefaultStyle = 'charcoal-gold'; $WarnScale = 0.8
. (Join-Path $PSScriptRoot 'rally-plate-text.ps1')   # PlateText: "RALLY" and the name, as every rally-plate logo has them

$files = @($Specs | % { $_ -split ';' } | ? { $_ } | % { if (Test-Path $_ -PathType Container) { Get-ChildItem $_ -Filter *.json | % FullName } else { $_ } })
$done = @{}
foreach ($f in $files) {
    $loc = (Get-Content $f -Raw | ConvertFrom-Json).Location
    if (-not $loc.GenLogo -or $done[$loc.Row]) { continue }
    $done[$loc.Row] = $true
    $name = $(if ($loc.PlateName) { $loc.PlateName } else { $loc.Name }).ToUpperInvariant()   # fork extension: PlateName
    $style = if ($loc.LogoStyle) { [string]$loc.LogoStyle } else { $DefaultStyle }
    $bg = Join-Path $assets "banner-round-$style.png"
    if (-not (Test-Path $bg)) {
        Write-Warning "$($loc.Row): no logo style '$style' (assets/rally-plate/banner-round-$style.png); using $DefaultStyle"
        $bg = Join-Path $assets "banner-round-$DefaultStyle.png"
    }
    $banner = New-Object System.Drawing.Bitmap $bg
    $g = [System.Drawing.Graphics]::FromImage($banner)
    $scale = PlateText $g $banner.Width $banner.Height $name 'white'
    $g.Dispose()
    # the 800x352 banner scaled to the logo's width (485x213), centred in its height
    $bmp = New-Object System.Drawing.Bitmap 485, 218, ([System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [System.Drawing.Graphics]::FromImage($bmp)
    $g.Clear([System.Drawing.Color]::Transparent)
    $g.InterpolationMode = 'HighQualityBicubic'; $g.PixelOffsetMode = 'HighQuality'; $g.CompositingQuality = 'HighQuality'
    $h = 352 * 485 / 800
    $wrap = New-Object System.Drawing.Imaging.ImageAttributes
    $wrap.SetWrapMode([System.Drawing.Drawing2D.WrapMode]::TileFlipXY)   # no dark fringe at the edges
    $g.DrawImage($banner, (New-Object System.Drawing.Rectangle 0, ([math]::Round((218 - $h) / 2)), 485, ([math]::Round($h))),
        0, 0, $banner.Width, $banner.Height, [System.Drawing.GraphicsUnit]::Pixel, $wrap)
    $png = Join-Path $Out "$($loc.Row).png"
    $bmp.Save($png, [System.Drawing.Imaging.ImageFormat]::Png)
    $g.Dispose(); $bmp.Dispose(); $banner.Dispose()
    Write-Host "logo $($loc.Row) -> $png"
    if ($scale -lt $WarnScale) {
        Write-Warning ("$($loc.Row): the location name is squeezed to {0:P0} of its width to fit the logo; a shorter name or an own logo.png reads better" -f $scale)
    }
}
