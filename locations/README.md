# locations/: your stages

This folder is where you work: the app and the command line read and write stage files here. It is **not part of
the repository** (git ignores everything in it except this README, the stage template and the licence), so what you
make here stays yours. Stages to share go in [`examples/`](../examples/README.md).

## Layout

One folder per location (a menu entry in the game), one file per stage:

```
locations/
  fr_la_fauge/                  a location (folder name = location id)
    location.toml               the location: id, menu name, country
    logo.png, tile.png          its menu images (optional, docs/menu-images.md)
    ss1.toml                    a stage: stage id fr_la_fauge_ss1
    ss1.art.png                 its menu art (optional)
    ss2.toml                    stage id fr_la_fauge_ss2
    ss2.pacenotes.json          its pacenotes changed by hand (the app's step 3)
    ss2.pacenotes.fast.json     a named version of them
    ss3.toml
```

Three rules:

1. **A location is a folder** with a `location.toml` in it.
2. **A stage is a `.toml` file** in that folder. Its **stage id** is `<folder>_<file name>`: `fr_la_fauge/ss1.toml`
   is `fr_la_fauge_ss1`. Commands take the stage id (`build fr_la_fauge_ss1`), and the stage's data goes to
   `data/fr_la_fauge_ss1/`.
3. **Files that belong to a stage start with its file name** (`ss2.pacenotes.json`, `ss1.art.png`).

Open a location in the app by its folder: `uv run --extra gui acr-map-generator-gui locations/fr_la_fauge`
opens the route file in it (the app's saved copy, `<name>.acrmg.kml`, when there is one). Keeping the route file
in the location's folder keeps everything about the location in one place.

Names: lowercase letters, digits and `_`. Renaming a folder or a file changes the stage id, so its data in `data/`
is then not found (rename that folder too, or build again).

## Getting stages here

- **From a route file (KML, KMZ, GPX, GeoJSON):** open it in the app and write the stage files (step 1), or
  `uv run acr-map-generator import-route --all <file>`. The file is one location, each of its folders a stage:
  `locations/<the file's name>/<stage code>.toml`, with `location.toml` made for a new location.
- **From an example:** copy the example's folder here, e.g. `examples/fr_la_fauge/` to `locations/fr_la_fauge/`
  (all of it: `location.toml`, the stage files, their `.pacenotes.json`; the route file too, to open it in the app).
  A stage file of the same name here is replaced.
- **By hand:** `uv run acr-map-generator new fr_la_fauge_ss4` makes `locations/fr_la_fauge/ss4.toml` from
  [`_template.toml`](_template.toml) (and `location.toml` for a new location; `--location` when the id alone does
  not tell the location). Fill in the TODOs, then `validate` and `build`.

The formats: [docs/stage-format.md](../docs/stage-format.md). Stage files are CC BY-SA 4.0 ([LICENSE](LICENSE)) when
you share them.
