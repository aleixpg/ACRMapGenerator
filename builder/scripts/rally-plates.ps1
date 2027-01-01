<#
.SYNOPSIS
  Draws the car's rally plate banners of every new location whose spec has Location.Plates, in the location's
  Location.LogoStyle (default charcoal-gold), "RALLY" and the location name in white Barlow Bold
  (scripts/rally-plate-text.ps1):
    <Out>/<Row>.round.png  800x352, transparent outside the plate: the car's round sticker, the location's menu logo at
                           full size: the round banner (assets/rally-plate/banner-round-<style>.png) and its text, or
                           an own logo (Location.LogoPng) as mods/additive/build.ps1 draws the menu logo: put in
                           the plate with Location.LogoFrame and its Logo* options (scripts/location-logo-frame.ps1
                           -Full), else fitted as it is (scripts/location-logo-png.ps1, 800x352)
    <Out>/<Row>.wide.png   800x240, opaque: the wide banner (assets/rally-plate/banner-wide-<style>.png) beside the race
                           number on the door's plate, with a border in the style's rim colour (8 px) unless
                           Location.PlateBorder is false
  The wide banner can have an own image instead, apart from the logo:
    Location.Plate {Png, Tag, Style, Zoom, OffsetX, OffsetY, Rotate, Background, Text, TextColour, TextOffsetY}:
      covering the wide banner (scripts/plate-wide.ps1), with the border unless Location.PlateBorder is false;
      Style defaults to Location.LogoStyle, Text writes "RALLY" and the location name, Tag false leaves the ACRMG tab out Read by `acr-additive menu-locations --logo-dir`
  (docs/menu-images.md), which writes them over vanilla Greece's textures into a DT_StickersTrackLogos row.
#>
param(
    [Parameter(Mandatory)][string[]]$Specs,     # stage spec files or directories (also one ';'-separated string, for pwsh -File)
    [Parameter(Mandatory)][string]$Out
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\mods\common\english.ps1')
Add-Type -AssemblyName System.Drawing
. (Join-Path $PSScriptRoot 'rally-plate-text.ps1')
New-Item -ItemType Directory -Force $Out | Out-Null
$assets = Join-Path $PSScriptRoot '..\assets\rally-plate'
$styles = Get-Content (Join-Path $assets 'styles.json') -Raw | ConvertFrom-Json
$DefaultStyle = 'charcoal-gold'; $Border = 8; $WarnScale = 0.8
$inv = [Globalization.CultureInfo]::InvariantCulture

# an own image's options as script arguments: style, size, place, turn, background and text
function ImageArgs($o, [string]$style, [string]$name) {
    $a = @('-In', $o.Png, '-Style', $(if ($o.Style) { [string]$o.Style } else { $style }))
    if ($o.Tag -eq $false) { $a += '-NoTag' }
    if ($o.Background) { $a += @('-Background', $o.Background) }
    if ($o.Text) {
        $a += @('-Text', $name, '-TextColour', $(if ($o.TextColour) { $o.TextColour } else { 'white' }))
        if ($null -ne $o.TextOffsetY) { $a += "-TextOffsetY:$(([double]$o.TextOffsetY).ToString($inv))" }
    }
    foreach ($k in 'Zoom', 'OffsetX', 'OffsetY', 'Rotate') {
        if ($null -ne $o.$k) { $a += "-${k}:$(([double]$o.$k).ToString($inv))" }   # one argument: a negative value is not read as a parameter
    }
    , $a
}
function Script([string]$file, [object[]]$a, [string]$what) {
    & pwsh -NoProfile -File (Join-Path $PSScriptRoot $file) @a | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "$file failed for $what" }
}

$files = @($Specs | % { $_ -split ';' } | ? { $_ } | % { if (Test-Path $_ -PathType Container) { Get-ChildItem $_ -Filter *.json | % FullName } else { $_ } })
$done = @{}
foreach ($f in $files) {
    $loc = (Get-Content $f -Raw | ConvertFrom-Json).Location
    if (-not $loc.Plates -or $done[$loc.Row]) { continue }
    $done[$loc.Row] = $true
    $name = $(if ($loc.PlateName) { $loc.PlateName } else { $loc.Name }).ToUpperInvariant()   # fork extension: PlateName
    $style = if ($loc.LogoStyle) { [string]$loc.LogoStyle } else { $DefaultStyle }
    if (-not $styles.$style) {
        Write-Warning "$($loc.Row): no logo style '$style' (assets/rally-plate/styles.json); using $DefaultStyle"
        $style = $DefaultStyle
    }
    $png = Join-Path $Out "$($loc.Row).round.png"
    if ($loc.LogoPng -and -not $loc.Logo) {
        # the own logo as the round sticker: in the plate with its options, or fitted as it is
        if ($loc.LogoFrame) {
            $o = [pscustomobject]@{ Png = $loc.LogoPng; Tag = $loc.LogoTag; Background = $loc.LogoBackground; Text = $loc.LogoText
                TextColour = $loc.LogoTextColour; TextOffsetY = $loc.LogoTextOffsetY; Zoom = $loc.LogoZoom; OffsetX = $loc.LogoOffsetX
                OffsetY = $loc.LogoOffsetY; Rotate = $loc.LogoRotate }
            Script 'location-logo-frame.ps1' ((ImageArgs $o $style $name) + @('-Out', $png, '-Full')) "$($loc.Row) round"
        }
        else { Script 'location-logo-png.ps1' @('-In', $loc.LogoPng, '-Out', $png, '-Width', 800, '-Height', 352) "$($loc.Row) round" }
    }
    else {
    # the round sticker: the round banner and its text, at full size
    $round = New-Object System.Drawing.Bitmap (Join-Path $assets "banner-round-$style.png")
    $g = [System.Drawing.Graphics]::FromImage($round)
    PlateText $g $round.Width $round.Height $name 'white' | Out-Null
    $g.Dispose()
    $round.Save($png, [System.Drawing.Imaging.ImageFormat]::Png); $round.Dispose()
    Write-Host "plate $($loc.Row) round -> $png"
    }
    if ($loc.Plate -and $loc.Plate.Png) {
        # an own image on the door's wide banner
        $a = (ImageArgs $loc.Plate $style $name) + @('-Out', (Join-Path $Out "$($loc.Row).wide.png"))
        if ($loc.PlateBorder -eq $false) { $a += '-NoBorder' }
        Script 'plate-wide.ps1' $a "$($loc.Row) wide"
        continue
    }
    # the door's wide banner: drawn on a 32-bit copy (the background is RGB), the border under the tab's top edge
    $bg = New-Object System.Drawing.Bitmap (Join-Path $assets "banner-wide-$style.png")
    $wide = New-Object System.Drawing.Bitmap 800, 240, ([System.Drawing.Imaging.PixelFormat]::Format32bppArgb)
    $g = [System.Drawing.Graphics]::FromImage($wide)
    $g.DrawImage($bg, 0, 0, 800, 240); $bg.Dispose()
    if ($loc.PlateBorder -ne $false) {
        $pen = New-Object System.Drawing.Pen ([System.Drawing.ColorTranslator]::FromHtml($styles.$style.rim)), $Border
        $pen.Alignment = 'Inset'
        $g.DrawRectangle($pen, 0, 0, 800, 240); $pen.Dispose()
    }
    $scale = WideText $g 800 240 $name
    $g.Dispose()
    $png = Join-Path $Out "$($loc.Row).wide.png"
    $wide.Save($png, [System.Drawing.Imaging.ImageFormat]::Png); $wide.Dispose()
    Write-Host "plate $($loc.Row) wide -> $png"
    if ($scale -lt $WarnScale) {
        Write-Warning ("$($loc.Row): the location name is squeezed to {0:P0} of its width on the door's plate; a shorter name reads better" -f $scale)
    }
}
