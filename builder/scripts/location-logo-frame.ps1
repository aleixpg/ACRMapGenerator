<#
.SYNOPSIS
  Puts an own image in the rally plate: the location's logo (485x218 RGBA PNG) for
  `acr-additive menu-locations --logo-dir` (docs/menu-images.md), placed as the generated plate is
  (scripts/menu-location-logos.ps1). Any input size and format System.Drawing reads.

  - The image covers the inside of the plate (assets/rally-plate/frame-mask.png): scaled to fill it with its aspect kept,
    centred, the rest cut off, over -Background (#rrggbb; default the style's plate colour, assets/rally-plate/styles.json),
    which shows where the image is transparent. -Zoom makes it larger (over 1) or smaller (down to 0.1, the background
    around it); -OffsetX / -OffsetY move its centre by a share of the inside's width / height (right, down). -Rotate
    turns it clockwise by degrees about its centre. They are held (by the turned image's bounding box) so that a larger
    image still covers the inside and a smaller one stays inside it.
  - Over it the frame of the style (frame-<style>.png: the rim, its shadow inside, the plate's shadow) and, unless
    -NoTag, the band with ACRMG (band-<style>.png). An unknown style is warned about and gets the default.
  - With -Text, "RALLY" and that name are written over it as the generated logo has them (scripts/rally-plate-text.ps1),
    in white with a soft shadow or in black (-TextColour), moved up or down by -TextOffsetY.
  - The 800x352 plate is scaled to the logo's width (485x213), centred in its height; with -Full it is written as it is
    (the car's round sticker, scripts/rally-plates.ps1).
#>
param(
    [Parameter(Mandatory)][string]$In,
    [Parameter(Mandatory)][string]$Out,
    [string]$Style = 'charcoal-gold',
    [switch]$NoTag,
    [double]$Zoom = 1,
    [double]$OffsetX = 0,
    [double]$OffsetY = 0,
    [string]$Background,
    [double]$Rotate = 0,
    [string]$Text,                                  # "RALLY" and this name over it, as the generated logo (upper case it)
    [ValidateSet('white', 'black')][string]$TextColour = 'white',
    [double]$TextOffsetY = 0,                       # the text moved down by these pixels of the 800x352 plate (up when negative)
    [switch]$Full                                   # the 800x352 plate itself, not scaled into the logo
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '..\mods\common\english.ps1')
Add-Type -AssemblyName System.Drawing
$assets = Join-Path $PSScriptRoot '..\assets\rally-plate'
$DefaultStyle = 'charcoal-gold'
if (-not (Test-Path (Join-Path $assets "frame-$Style.png"))) {
    Write-Warning "no logo style '$Style' (assets/rally-plate/frame-$Style.png); using $DefaultStyle"
    $Style = $DefaultStyle
}
# pixel work only (int ARGB arrays): no System.Drawing types in the compiled code
if (-not ('FramePixels' -as [type])) {
    Add-Type -TypeDefinition @'
public static class FramePixels
{
    // each pixel's alpha times the mask's (its red channel)
    public static void Mask(int[] px, int[] mask)
    {
        for (int i = 0; i < px.Length; i++)
        {
            int a = (int)((uint)px[i] >> 24) * (mask[i] >> 16 & 255) / 255;
            px[i] = (a << 24) | (px[i] & 0xFFFFFF);
        }
    }

    // bounding box of the mask's white: x0, y0, x1, y1
    public static int[] Bounds(int[] mask, int w, int h)
    {
        int x0 = w, y0 = h, x1 = -1, y1 = -1;
        for (int y = 0; y < h; y++)
            for (int x = 0; x < w; x++)
                if ((mask[y * w + x] >> 16 & 255) > 8) { if (x < x0) x0 = x; if (y < y0) y0 = y; if (x > x1) x1 = x; if (y > y1) y1 = y; }
        return new[] { x0, y0, x1, y1 };
    }
}
'@
}
$fmt = [System.Drawing.Imaging.PixelFormat]::Format32bppArgb
function Pixels($bmp) {
    $r = [System.Drawing.Rectangle]::new(0, 0, $bmp.Width, $bmp.Height)
    $d = $bmp.LockBits($r, [System.Drawing.Imaging.ImageLockMode]::ReadOnly, $fmt)
    $px = [int[]]::new($bmp.Width * $bmp.Height)
    for ($y = 0; $y -lt $bmp.Height; $y++) { [Runtime.InteropServices.Marshal]::Copy([IntPtr]::Add($d.Scan0, $y * $d.Stride), $px, $y * $bmp.Width, $bmp.Width) }
    $bmp.UnlockBits($d)
    , $px
}
function SetPixels($bmp, [int[]]$px) {
    $r = [System.Drawing.Rectangle]::new(0, 0, $bmp.Width, $bmp.Height)
    $d = $bmp.LockBits($r, [System.Drawing.Imaging.ImageLockMode]::WriteOnly, $fmt)
    for ($y = 0; $y -lt $bmp.Height; $y++) { [Runtime.InteropServices.Marshal]::Copy($px, $y * $bmp.Width, [IntPtr]::Add($d.Scan0, $y * $d.Stride), $bmp.Width) }
    $bmp.UnlockBits($d)
}
$wrap = [System.Drawing.Imaging.ImageAttributes]::new()
$wrap.SetWrapMode([System.Drawing.Drawing2D.WrapMode]::TileFlipXY)   # no dark fringe at the edges
function Quality($g) {
    $g.InterpolationMode = 'HighQualityBicubic'; $g.PixelOffsetMode = 'HighQuality'; $g.CompositingQuality = 'HighQuality'
}

$inPath = (Resolve-Path $In).Path
$outPath = [IO.Path]::GetFullPath($Out)
New-Item -ItemType Directory -Force (Split-Path -Parent $outPath) | Out-Null

$mask0 = [System.Drawing.Bitmap]::new((Join-Path $assets 'frame-mask.png'))
$W = $mask0.Width; $H = $mask0.Height
$mask = $mask0.Clone([System.Drawing.Rectangle]::new(0, 0, $W, $H), $fmt); $mask0.Dispose()
$mpx = Pixels $mask; $mask.Dispose()
$bb = [FramePixels]::Bounds($mpx, $W, $H)
$bw = $bb[2] - $bb[0] + 1; $bh = $bb[3] - $bb[1] + 1

# the image covering the inside's bounding box: centred, then zoomed and moved, still covering it
$src = [System.Drawing.Bitmap]::new($inPath)
$Zoom = [math]::Min(8.0, [math]::Max(0.1, $Zoom))
$s = [math]::Max($bw / $src.Width, $bh / $src.Height) * $Zoom
$dw = $src.Width * $s; $dh = $src.Height * $s
$Rotate = (($Rotate + 180) % 360 + 360) % 360 - 180
$rad = $Rotate * [math]::PI / 180
$rw = [math]::Abs($dw * [math]::Cos($rad)) + [math]::Abs($dh * [math]::Sin($rad))   # the turned image's bounding box
$rh = [math]::Abs($dw * [math]::Sin($rad)) + [math]::Abs($dh * [math]::Cos($rad))
$mx = [math]::Abs($rw - $bw) / 2 / $bw; $my = [math]::Abs($rh - $bh) / 2 / $bh
$OffsetX = [math]::Max(-$mx, [math]::Min($mx, $OffsetX)); $OffsetY = [math]::Max(-$my, [math]::Min($my, $OffsetY))
$cx = $bb[0] + $bw / 2 + $OffsetX * $bw; $cy = $bb[1] + $bh / 2 + $OffsetY * $bh
if (-not $Background) { $Background = (Get-Content (Join-Path $assets 'styles.json') -Raw | ConvertFrom-Json).$Style.plate }
if ($Background -notmatch '^#[0-9a-fA-F]{6}$') { throw "-Background ${Background}: #rrggbb" }
$plate = [System.Drawing.Bitmap]::new($W, $H, $fmt)
$g = [System.Drawing.Graphics]::FromImage($plate)
$g.Clear([System.Drawing.ColorTranslator]::FromHtml($Background)); Quality $g
$g.TranslateTransform([float]$cx, [float]$cy); $g.RotateTransform([float]$Rotate)
$g.DrawImage($src, [System.Drawing.RectangleF]::new([float](-$dw / 2), [float](-$dh / 2), [float]$dw, [float]$dh),
    [System.Drawing.RectangleF]::new(0, 0, $src.Width, $src.Height), [System.Drawing.GraphicsUnit]::Pixel)
$g.Dispose()
$iw = $src.Width; $ih = $src.Height; $src.Dispose()
$px = Pixels $plate
[FramePixels]::Mask($px, $mpx)
SetPixels $plate $px

# the frame and the band over it
$g = [System.Drawing.Graphics]::FromImage($plate)
$layers = @("frame-$Style.png") + $(if ($NoTag) { @() } else { @("band-$Style.png") })
foreach ($l in $layers) {
    $b = [System.Drawing.Bitmap]::new((Join-Path $assets $l))
    $g.DrawImage($b, 0, 0, $W, $H)
    $b.Dispose()
}
if ($Text) {
    . (Join-Path $PSScriptRoot 'rally-plate-text.ps1')
    $scale = PlateText $g $W $H $Text $TextColour $TextOffsetY
    if ($scale -lt 0.8) { Write-Warning ("the location name is squeezed to {0:P0} of its width to fit the logo" -f $scale) }
}
$g.Dispose()
if ($Full) {
    $plate.Save($outPath, [System.Drawing.Imaging.ImageFormat]::Png)
    $plate.Dispose(); $wrap.Dispose()
    Write-Host ("plate {0}: {1}x{2} in the plate ({3}{4}) -> {5}" -f (Split-Path $inPath -Leaf), $iw, $ih, $Style, $(if ($NoTag) { ', no ACRMG band' } else { '' }), $outPath)
    return
}

# the 800x352 plate scaled to the logo's width (485x213), centred in its height, as menu-location-logos.ps1
$bmp = [System.Drawing.Bitmap]::new(485, 218, $fmt)
$g = [System.Drawing.Graphics]::FromImage($bmp)
$g.Clear([System.Drawing.Color]::Transparent); Quality $g
$lh = $H * 485 / $W
$g.DrawImage($plate, [System.Drawing.Rectangle]::new(0, [math]::Round((218 - $lh) / 2), 485, [math]::Round($lh)),
    0, 0, $W, $H, [System.Drawing.GraphicsUnit]::Pixel, $wrap)
$g.Dispose(); $plate.Dispose(); $wrap.Dispose()
$bmp.Save($outPath, [System.Drawing.Imaging.ImageFormat]::Png)
$bmp.Dispose()
Write-Host ("logo {0}: {1}x{2} in the plate ({3}{4}, zoom {5:0.###}, offset {6:0.###} {7:0.###}, turned {10:0.#}, background {8}) -> {9}" -f (Split-Path $inPath -Leaf),
    $iw, $ih, $Style, $(if ($NoTag) { ', no ACRMG band' } else { '' }), $Zoom, $OffsetX, $OffsetY, $Background, $outPath, $Rotate)
