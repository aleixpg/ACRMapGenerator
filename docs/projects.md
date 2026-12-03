# Projects

A project is one location (a menu entry in the game) and its stages, in one folder. Everything you make for it, and
everything the build makes from it, is in that folder.

## The projects folder

Projects are kept in the projects folder: by default `ACR Map Generator` in your user folder on Windows
(`%USERPROFILE%\ACR Map Generator`, outside the folders OneDrive syncs by default) and in `Documents` on Linux and
macOS. The app's **Settings** shows it and changes it. When the old folder has projects, the app asks whether to
**move** them to the new one or **copy** them (all of each project, builds included); nothing is changed when that
fails half-way. The command line reads the same setting.

A project opened from another folder works where it is, and the app remembers it.

## Layout

```
ACR Map Generator/              the projects folder
  la_fauge/                     a project (folder name = location id)
    la_fauge.acrmg                the project file: [location] id, menu name, country; [author]; app_version
    logo.png, tile.png            the location's menu images (optional, docs/menu-images.md)
    .manifest.json                what was downloaded for the project, and when (hidden)
    _draw/                        roads for drawing on the map (a cache)
    ss1/                          a stage: stage id la_fauge_ss1
      ss1.route.geojson             its route: the line, its marks, its side roads (see Route files below)
      ss1.toml                      the stage file (docs/stage-format.md)
      ss1.art.png                   its menu art (optional)
      ss1.pacenotes.json            its pacenotes changed by hand
      ss1.pacenotes.fast.json       a named version of them
      build/                        what the build downloads and computes (a cache)
      stage_ir/<IR id>/             the Stage IRs for the builder (docs/stage-ir.md)
    ss2/
    ...
```

Three rules:

1. **A project is a folder** with `<folder name>.acrmg` in it.
2. **A stage is a folder** in the project with `<folder name>.toml` in it. Its **stage id** is
   `<project>_<stage>`: `la_fauge/ss1/ss1.toml` is `la_fauge_ss1`. Commands take the stage id
   (`build la_fauge_ss1`).
3. **Files that belong to a stage start with its name** (`ss1.pacenotes.json`, `ss1.art.png`).

Names: lowercase letters, digits and `_`.

What is yours and what the app makes again:

| | | |
|---|---|---|
| `<location>.acrmg`, `<stage>/<stage>.route.geojson`, `<stage>/<stage>.toml`, `<stage>.pacenotes*.json`, images | what you make | small: keep it, share it |
| `<stage>/stage_ir/` | the results | about 60 MB a stage; the build makes it again |
| `<stage>/build/`, `_draw/`, `.manifest.json` | the cache | hundreds of MB a stage; can be deleted, at the cost of downloading again |

## In the app

- **New project**: a name and a country (two-letter ISO code, e.g. `FR`). Empty: the stages are then drawn on the
  map (right-click the location in the tree: New stage, or N). From a route file (KML, KMZ, GPX, GeoJSON) made
  elsewhere: one stage per folder of the file; the file itself is only read, the project keeps its own copy of each
  stage's route.
- **Fetch** (Route) gets a stage's data around its line (terrain, OSM roads, canopy, point cloud, aerial imagery)
  and measures the line on it: the LiDAR suggestion and the stretches to check are listed under Checks, and the map's
  LiDAR views turn on. It is on for a stage with no data yet or whose line changed; data is downloaded again only
  where the line moved more than 10 m from the line it was fetched around (those stretches show as red dashes).
  Edits are saved first.
- **Delete stage** (right-click a stage in the tree): a new stage not saved yet is removed at once. A stage in the
  project is struck through until Save, which puts its whole folder (route, stage file, pacenotes, the data fetched,
  Stage IRs) into the recycle bin; restored from there, it is back when the project opens again. Until Save,
  right-click, Keep stage, takes it back. A folder larger than the recycle bin may be deleted outright by the
  system; a stage installed in the game stays there.
- **Open**: a project's `.acrmg` file.
- **Save** (Ctrl+S) writes the project: each stage's route file, and the pacenotes changed in Pacenotes (over the
  version in use).

The location's name (e.g. "La Fauge") is the project's, and the project folder's name is that name as an id
(`la_fauge`). Write it without the country: the country is the project file's `country`, shown by its flag in
the game's menu.

**Renaming the location** (Route) renames the project folder on the next Save, after you confirm: the stage ids
(`la_fauge_ss1` becomes `lozere_2026_ss1`), the Stage IR ids that were the stage ids and the stages' route files move
with it. **Renaming a stage** (its code, e.g. SS1 to SS4) works the same way: `ss1/ss1.toml` becomes `ss4/ss4.toml`,
with its `ss1.*` files (its route file too), its build, its Stage IRs and its names in the file (`[stage]`, `[event] code`). A stage
already installed in the game stays there under its old name and is not updated any more: remove it there, then
build and install it again.

When a project opens, the app warns when it is in a folder OneDrive syncs (builds are many large files) or was saved
by a newer version of the app.

## Route files

Each stage's route is in its own file, `<stage>/<stage>.route.geojson`: GeoJSON (RFC 7946, WGS84 longitude and
latitude), so any GIS tool reads it. It is a FeatureCollection whose `properties` hold the stage's code (`SS1`), place
(its menu name, `Maurines`), line colour and whether it has side roads of its own, and whose features each have a
`role`:

| `role` | Geometry | |
|---|---|---|
| `route` | LineString | the stage's line in driving order |
| `mark` | Point | a timing point or a surface change, named as in a route file without the stage code: `start`, `split`, `finish`, `stop`, `TarmacSmooth`, `start GravelHard` ([route-import.md](route-import.md)) |
| `side_road` | LineString | a side road from its junction to the tape, named `<name> <surface>` |
| `side_zone` | Polygon | where side roads reach `length_m` |

The app writes these files; a route file (KML, KMZ, GPX, GeoJSON) is only read, by New project, which makes a project of
it. The build reads each stage's route file: its line is the road the build follows; Write stage file and Build
put the rest (timing, surfaces, side roads) in its stage file.

## Moving a project to another computer

Zip its folder and unzip it into the other computer's projects folder. To keep the zip small, leave out the stages'
`build/` and `stage_ir/` and `_draw/`: the build makes them again.

## From 0.2.0

0.2.0 kept the work in the source tree: `locations/<location>/` (`location.toml`, the route file, `<stage>.toml`),
`data/<stage>/` and `out/<location>/stage_ir/`. The first start of 0.3.0 moves each location into a project in the
projects folder (`location.toml` becomes `<location>.acrmg`, `data/<stage>/` becomes `<stage>/build/`, the Stage
IRs go into their stage's folder), and the co-driver's recordings and voices and `local/` into the app data folder.
Everything is copied and checked before the old folders are removed; when anything fails, they stay as they were.
