# Menu images

The images a stage shows in the game's menus. The format follows what the acr-extrastages fork will read from a
Stage IR (`menu/logo.png`, `menu/tile.png`, `menu/art.png`). The logo, the tile and the stage art are all used: chosen
and placed in 7 · Menu (below). Without them the builder uses a generated logo plate and the template location's
pictures.

## What belongs to what

ACR groups stages under a **location** (e.g. "Wales", "Alsace"). A location has a logo and a tile; each stage has its
own artwork. Route map, track map and height profile are always drawn by the builder from the centreline, so they need
no files.

| Image | Belongs to | Menu use | Target size | Notes |
|---|---|---|---|---|
| **logo** | location | logo plate (main menu, track select) | 485 × 218, PNG with transparency | text and emblem only, readable small |
| **tile** | location | portrait card on the main menu | 406 × 737, PNG | key art for the area |
| **art** | stage | stage backdrop 1325 × 922, variant banner 1720 × 448, lobby thumbnail 170 × 100, all cropped from one image | at least 1920 × 1080, landscape PNG | keep the subject centred; no text or logos near the edges |

Any size is accepted. Each slot is the largest crop of its shape, moved and made smaller as 7 · Menu places it
(below), so leave margins. The app keeps a chosen tile or art as an 8-bit RGB PNG of at most 3840 px on its longer
side; transparent parts become black, as the game's pictures are opaque.

## What 7 · Menu shows

Above the logo, 7 · Menu lists what the game's menu will carry for the project, worked out from the Stage IRs the way
Install does. It is read only; a stage not built yet says it is measured at Build.

- **The location:** its name (up to the first comma), its country's flag, its surface split (its stages' split weighted
  by their length), the info box's text (the first stage's place, its data's attribution and "Made with ACR Map
  Generator") and its difficulty (the mean of its stages', rounded half up as the game's own locations are).
- **Each stage:** its name, its length (km, three places), its start as the game writes it (`52°27'N 3°41'W`), its
  sectors (every split when there are three or more, else the splits nearest a third and two thirds) with the length
  and the surface of most of each, its surface split, its elevation, its difficulty and its road width (the median
  width of its timed road, measured by Build).
- **Each variant of a stage** (1 · Route, under the stage): a stage with variants is its name over a row for the full
  stage and one for each variant, named as 1 · Route's tree names them, with the name the game's menu lists under it;
  a variant has the same values from its own Stage IR. Its surface split is its own only when the stage's is mixed (one kind
  too), else the template's, as the builder does. A variant in the stage file and not built yet says it is measured at
  Build; one built and since removed says Build leaves it out. The location's split and difficulty are worked out
  from the full stages alone. A variant shows the stage's pictures.
- **The difficulty** (1-10) is estimated from the stage's pacenotes when Build makes its Stage IR: tight corners
  (severity 1 and 2, hairpins, squares) and corners per km, more on snow, on a road whose surface changes and on a road
  narrower than 4 m. Fitted on the game's own stages, it gives seven of nine exact and all within one step, so it is
  shown as an estimate (±1), its inputs in the tooltip. The game sets its own per track, by hand, the same for a short
  and a long stage, so length plays no part. The snow, surface change and width terms are not yet checked against the
  game's gravel or snow stages.
- **The template's values** are in grey italics: the difficulty of a stage whose Stage IR was built before the
  estimate (Hafren South's 7; its location Alsace's 5, Wales' 6 or Livigno's 3, by its surface) and its road width
  (4.5 m), and, until the project gives its own, the backdrop, banner, lobby picture and tile (Wales'). The route map,
  the track map and the elevation are drawn from the route.

## Your own tile and stage pictures

Under the stages, 7 · Menu has a place for the **location tile** and one for each **stage picture**. **+ Choose an
image…** takes a PNG, JPG, WebP, SVG, BMP, GIF or TIFF of any size (an SVG is drawn 2400 px on its longer side first)
and keeps it in the project: the tile as `tile.png`, a stage's picture as `<stage>/<stage>.art.png`.

The image is shown with a frame for each slot the game cuts from it: the tile (406 × 737), or the stage's backdrop
(1325 × 922), banner (1720 × 448) and lobby picture (170 × 100). Each frame is the largest crop of its shape; drag to
move the frames together, and the slider zooms in (up to 8 times), or the wheel once the image is clicked (so a page
scrolled with the wheel is not caught by it). Beside it, each slot is drawn as the game will show it. **Reset** puts
the frames back centred and largest, **Another image…** replaces the image and **Remove** takes it away: the
template's pictures are used again.

These changes are kept for the project's **Save** (the bar's Save, Ctrl+S, or **Save** on the line at the top of
7 · Menu while there are some), as every change in 7 · Menu is: the logo's and the door plate's too
([below](#your-own-logo)). Until then they wait in the project's `_menu_draft/` folder, are shown as they
will be and stay there when the app is closed, as Terrain's changes do. **Discard** drops them. Install uses what is
saved. A project's zip leaves the folder out.

Where the frames are is kept only when not the default: the tile's in the project file, a stage's in its stage file.

```toml
[location]            # the project file
tile_zoom = 1.3       # the tile's crop made smaller by this (1 to 8)
tile_x = 0.6          # its centre, a share of the image's width (0.5: the middle)
tile_y = 0.4          # likewise, of its height

[install]             # a stage file
art = { zoom = 1.5, x = 0.7, y = 0.3 }  # the stage picture's crops, as the tile's
```

Install passes the images and their placement to the builder itself (`gen-ir-spec.ps1 -TilePng`, `-ArtPng`), so a
new picture needs no new Build; installed stages show as out of date until installed again. An image in `local/`
(below) wins over the project's: 7 · Menu says so, and it is taken away there by hand.

## Where the files live

```
<location>/<location>.acrmg            [location]: id, name (menu text), country (ISO 3166 alpha-2)
<location>/logo.png
<location>/tile.png
<location>/<stage>/<stage>.toml         a stage
<location>/<stage>/<stage>.art.png      its art
```

They sit in the stage's project ([projects.md](projects.md)); a shared project in `examples/<location>/` has the
same layout.

The Stage IR export copies them into `menu/` in each IR folder, and the builder reads all three from there when it
is run on its own (`gen-ir-spec.ps1`); the app's Install passes the project's files instead, so they are never older
than the project. stage.json `menu` records each file's origin. Stages that share a location ship the same logo and
tile. When a file is missing:
- **art**: the template's backdrop, banner and lobby picture (Hafren South's). Later: one drawn from the stage's
  terrain.
- **logo / tile**: the builder's defaults (generated "RALLY <location>" plate, the template location's tile).

## The generated logo's style

Without a `logo.png`, the builder draws the location's logo: a rally plate with "RALLY" and the location's name.
7 · Menu shows it in each of its eleven styles, drawn with the location's name as the builder will (it needs PowerShell
7, as Install does), and keeps the one picked in the project file:

```toml
[location]
logo_style = "petrol-white"  # charcoal-gold (the default), green-gold, navy-white, petrol-white, burgundy-gold, maroon-white,
                             # charcoal-orange, purple-gold, brown-gold, slate-white, orange-white
```

Install passes it to the builder (`gen-ir-spec.ps1 -LogoStyle`); installed stages are out of date until installed
again. A long name is made narrower to fit, never smaller; one squeezed below 80% of its width gets a warning in the
install's log.

## Your own logo

7 · Menu's last tile, the dashed plate **+ Your own image…**, takes an image of your own: PNG, JPG, WebP, SVG, BMP, GIF or
TIFF, any size. Saved, the app keeps it as the project's `logo.png` (written as PNG; an SVG is drawn 2400 px on its longer
side) and shows it as the builder will draw it:

- **Put it in the plate** (on by default): the image covers the inside of the rally plate, centred, the rest cut off,
  under the frame picked in **Frame** below the preview, one swatch per style (`scripts/location-logo-frame.ps1`). **With the ACRMG band** (on by default)
  keeps the band at the bottom of the plate. In the large preview, drag the image to move it, zoom it with the
  wheel (once the preview is clicked, so scrolling the page past it does not) or the slider (from a tenth to 8 times covering the plate) and turn it with the second slider (it stops at 0°;
  the box beside it takes an exact angle). A larger image
  always covers the plate and a smaller one stays inside it. **Background** is the colour around a smaller image and
  behind transparent parts (**Plate colour**: the style's). **Reset** puts the image back, centred, covering the
  plate, unturned. **Write RALLY and the name** puts the generated logo's text over it, in white (with its shadow) or
  black; **Text up / down** moves it.
- Off: the image is fitted into the menu's 485 × 218 logo as it is (`scripts/location-logo-png.ps1`: a white
  background touching the border is cleared, the rest cropped to what is drawn and scaled to fit), for an image that
  is a logo already. The styles are not used.

They are kept in the project file, written only when not the default:

```toml
[location]
logo_frame = false  # an own logo.png fitted as it is, not put in the plate
logo_tag = false    # an own logo.png put in the plate without its ACRMG band
logo_zoom = 1.5     # the image's size, 1 covering the plate (0.1 to 8)
logo_x = -0.25      # its centre moved right, by a share of the plate's inside width (left when negative)
logo_y = 0.1        # its centre moved down, by a share of the inside's height
logo_rotate = -12.0 # turned clockwise, in degrees (anticlockwise when negative)
logo_background = "#ffffff"  # behind it (default: the style's plate colour)
logo_text = true    # "RALLY" and the location's name over it
logo_text_colour = "black"  # white (the default) or black
logo_text_y = -20.0 # the text moved down, pixels of the 800 x 352 plate (up when negative)
```

Clicking a style's tile uses that style's generated plate instead; the image stays in the project, with its frame and
options, and clicking its tile uses it again (`logo_own = false` while a style is used over it; the frame is
`logo_frame_style`). **Remove** takes the image away and the generated plate is used again.

Every change here (the style, the image, its options, the door plate below and a template used) waits for the
project's **Save**, as the stage pictures do ([above](#your-own-tile-and-stage-pictures)): until then it is kept in
`_menu_draft/` (`logo.json`, and `logo.png` or `plate.png` chosen), shown as it will be, and **Discard** drops it.
Saved, it marks installed stages out of date until installed again.

A `logo.png` in `local/` (below) wins over the project's: 7 · Menu says so, and it is taken away by hand.

### My templates

**Save as my template…** over the large preview keeps the image, its frame and how it is shown (every option
above) under a name, to use again for other locations. Templates are the app's, not a project's: they are kept in
`logo-templates/<name>/` in the app data folder (`logo.png`, `template.json` and `preview.png`, the menu's logo as it
was saved) and listed after the styles in every project. Clicking one copies its image into the project as
`logo.png` and writes its style and options into the project file, in place of an own image already there; it can be
moved and changed from there as any own image. The **×** on a template's tile deletes it; projects that used it keep
their `logo.png`.

## Rally plates on the cars

The game puts each location's banners on the cars: a wide banner beside the race number on the door's plate
(800 × 240) and a round sticker (800 × 352). Install draws them for your location in the logo's style, with RALLY and
the location's name (the builder's `scripts/rally-plates.ps1`). The round one is the location logo above at full
size, whichever it is: the generated one, or your own image as you put it there (in the plate or fitted as it is).
The wide one has the style's map, an ACRMG tab at the top left and the text on the left, or an image of your own,
chosen apart from the logo (below).

7 · Menu shows the door plate under the logo. **Border in the style's rim colour** (on by default) frames the wide
banner; off, the map runs to its edges. It is kept in the project file only when off:

```toml
[location]
plate_border = false  # the door's rally plate banner without its border
```

### Your own image on the door banner

Under the door plate, **+ Your own image…** puts an image of your own (PNG, JPG, WebP, SVG, BMP, GIF or TIFF) on the
**door banner**, apart from the logo. Saved, it is kept in the project's folder as `plate.png` and copied into the Stage
IR's `menu/` folder on export.

It is moved and zoomed on the door plate's picture, as the logo is: drag the image, the wheel or the slider zooms
it, Turn rotates it, and the options are the logo's: **With the ACRMG band** (on the door banner, the ACRMG tab at the top
left), **Write RALLY and the name** in white or black text, **Text up / down**, **Background** behind the image's
transparent parts and **Frame**, the style whose plate and rim colours it is drawn in (by default the logo's). The
image covers the banner (800 × 240), with the border in the frame's rim colour when **Border in the style's rim
colour** is on.

It is kept in the project file's `[location]`, `plate_*` keys beside the logo's `logo_*` ones (only those that
differ from the defaults):

```toml
[location]
plate_style = "navy-white"  # the frame of the door's wide banner
plate_text = true
plate_y = 0.0555
```

Remove takes the image away: the style's banner is drawn again.

Stages installed before the plates, or with another border, style or image, show as out of date until installed again.

## Local-only images

Images you may use privately but not publish, such as an event's real rally plate with its organiser and
federation marks, go in `local/` in the app data folder, outside every project:

```
local/locations/<location>/logo.png
local/locations/<location>/tile.png
local/locations/<location>/<stage>.art.png
```

`local/` wins over the project's files. The IR marks such images with `"origin": "local"`, so a public release
bundle leaves them out. Never put them in `examples/`; the content guard only accepts images that can be shared under
CC BY-SA.

## Locations and events

A location can be a region ("Corsica") or an event-style grouping ("Japan 2026"). Name it after **places and years
only**. Event names and logos such as "Rally Japan", "Tour de Corse" or "WRC" are trademarks. Don't use their names as
location names, and never their official logos or artwork. A generated plate or your own design in the event's spirit
is fine.

## Rights

Images in a location's folder are stage data, licensed **CC BY-SA 4.0** like the stage files when shared. Only submit images
you may license that way:
- your own drawings, renders and photos;
- renders made with this tool from open data (credit the data: IGN, OSM; see [licensing.md](licensing.md));
- openly licensed images that allow CC BY-SA reuse, with their credit in the location/stage file.

Not allowed: game art or screenshots of game assets, official event or manufacturer logos, photos from the web without
a compatible licence.
