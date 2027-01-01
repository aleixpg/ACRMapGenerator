<#
.SYNOPSIS
  Puts an own image on the wide banner of the door's rally plate (800x240 PNG, opaque) for scripts/rally-plates.ps1.
  Any input size and format System.Drawing reads.

  - The image covers the banner: scaled to fill it with its aspect kept, centred, the rest cut off, over -Background
    (#rrggbb; default the style's plate colour, assets/rally-plate/styles.json). -Zoom (0.1 to 8), -OffsetX / -OffsetY
    (a share of the banner's width / height) and -Rotate (degrees, clockwise) size, move and turn it, held as in
    scripts/location-logo-frame.ps1 so that a larger image still covers the banner and a smaller one stays in it.
  - Over it, unless -NoBorder, an 8 px border in the style's rim colour; unless -NoTag, the ACRMG tab at the top left
    (wide-tab-<style>.png); with -Text, "RALLY" and that name left-aligned (scripts/rally-plate-text.ps1 WideText), in
    white with its shadow or black (-TextColour), moved down by -TextOffsetY pixels.
#>
param(
    [Parameter(Mandatory)][string]$In,
    [Parameter(Mandatory)][string]$Out,
    [string]$Style = 'charcoal-gold',
    [switch]$NoTag,
    [switch]$NoBorder,
    [double]$Zoom = 1,
    [double]$OffsetX = 0,
    [double]$OffsetY = 0,
    [string]$Background,
    [double]$Rotate = 0,
    [string]$Text,                                  # "RALLY" and this name over it (upper case it)
    [ValidateSet('white', 'black')][string]$TextColour = 'white',
    [double]$TextOffsetY = 0
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\mods\common\english.ps1')
Add-Type -AssemblyName System.Drawing
$assets = Join-Path $PSScriptRoot '..\assets\rally-plate'
$styles = Get-Content (Join-Path $assets 'styles.json') -Raw | ConvertFrom-Json
if (-not $styles.$Style) { Write-Warning "no logo style '$Style' (assets/rally-plate/styles.json); using charcoal-gold"; $Style = 'charcoal-gold' }
$W = 800; $H = 240; $Border = 8
$fmt = [System.Drawing.Imaging.PixelFormat]::Format32bppArgb
$inPath = (Resolve-Path $In).Path
$outPath = [IO.Path]::GetFullPath($Out)
New-Item -ItemType Directory -Force (Split-Path -Parent $outPath) | Out-Null

$src = [System.Drawing.Bitmap]::new($inPath)
$Zoom = [math]::Min(8.0, [math]::Max(0.1, $Zoom))
$s = [math]::Max($W / $src.Width, $H / $src.Height) * $Zoom
$dw = $src.Width * $s; $dh = $src.Height * $s
$Rotate = (($Rotate + 180) % 360 + 360) % 360 - 180
$rad = $Rotate * [math]::PI / 180
$rw = [math]::Abs($dw * [math]::Cos($rad)) + [math]::Abs($dh * [math]::Sin($rad))
$rh = [math]::Abs($dw * [math]::Sin($rad)) + [math]::Abs($dh * [math]::Cos($rad))
$mx = [math]::Abs($rw - $W) / 2 / $W; $my = [math]::Abs($rh - $H) / 2 / $H
$OffsetX = [math]::Max(-$mx, [math]::Min($mx, $OffsetX)); $OffsetY = [math]::Max(-$my, [math]::Min($my, $OffsetY))
$cx = $W / 2 + $OffsetX * $W; $cy = $H / 2 + $OffsetY * $H
if (-not $Background) { $Background = $styles.$Style.plate }
if ($Background -notmatch '^#[0-9a-fA-F]{6}$') { throw "-Background ${Background}: #rrggbb" }

$bmp = [System.Drawing.Bitmap]::new($W, $H, $fmt)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.Clear([System.Drawing.ColorTranslator]::FromHtml($Background))
$g.InterpolationMode = 'HighQualityBicubic'; $g.PixelOffsetMode = 'HighQuality'; $g.CompositingQuality = 'HighQuality'
$g.TranslateTransform([float]$cx, [float]$cy); $g.RotateTransform([float]$Rotate)
$g.DrawImage($src, [System.Drawing.RectangleF]::new([float](-$dw / 2), [float](-$dh / 2), [float]$dw, [float]$dh),
    [System.Drawing.RectangleF]::new(0, 0, $src.Width, $src.Height), [System.Drawing.GraphicsUnit]::Pixel)
$g.ResetTransform()
$iw = $src.Width; $ih = $src.Height; $src.Dispose()
if (-not $NoBorder) {
    $pen = [System.Drawing.Pen]::new([System.Drawing.ColorTranslator]::FromHtml($styles.$Style.rim), $Border)
    $pen.Alignment = 'Inset'
    $g.DrawRectangle($pen, 0, 0, $W, $H); $pen.Dispose()
}
if (-not $NoTag) {
    $tab = [System.Drawing.Bitmap]::new((Join-Path $assets "wide-tab-$Style.png"))
    $g.DrawImage($tab, 0, 0, $W, $H); $tab.Dispose()
}
if ($Text) {
    . (Join-Path $PSScriptRoot 'rally-plate-text.ps1')
    $scale = WideText $g $W $H $Text $TextColour $TextOffsetY
    if ($scale -lt 0.8) { Write-Warning ("the location name is squeezed to {0:P0} of its width on the door's plate" -f $scale) }
}
$g.Dispose()
$bmp.Save($outPath, [System.Drawing.Imaging.ImageFormat]::Png); $bmp.Dispose()
Write-Host ("plate wide {0}: {1}x{2} ({3}, zoom {4:0.###}, offset {5:0.###} {6:0.###}, turned {7:0.#}) -> {8}" -f (Split-Path $inPath -Leaf), $iw, $ih, $Style, $Zoom, $OffsetX, $OffsetY, $Rotate, $outPath)
