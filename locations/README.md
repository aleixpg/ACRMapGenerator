# locations/: your stages

This folder is where you work: the app and the command line read and write stage files here. It is **not part of
the repository** (git ignores everything in it except this README, the stage template and the licence), so what you
make here stays yours. Stages to share go in [`examples/`](../examples/README.md).

## Layout

One folder per location (a menu entry in the game), one file per stage:

```
locations/
  fr_la_fauge/                  a location (folder name = location id)
    location.toml               the location: id, menu name, country, author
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
   is `fr_la_fauge_ss1`. Commands take the stage id (`build fr_la_fauge_ss1`); the stage's cache goes to
   `data/fr_la_fauge_ss1/` and its Stage IR to `out/fr_la_fauge/stage_ir/fr_la_fauge_ss1/`.
3. **Files that belong to a stage start with its file name** (`ss2.pacenotes.json`, `ss1.art.png`).

The app's Save writes the route file here too, as `<location>.acrmg.kml` (`fr_la_fauge/fr_la_fauge.acrmg.kml`), so
everything about a location is in its folder; the route file you opened, wherever it is, is only read. Opening that
route file again opens the saved one, and so does opening the folder:
`uv run --extra gui acr-map-generator-gui locations/fr_la_fauge`.

Write the location's name without the country (`La Fauge`, not `FR La Fauge`): the country is `location.toml`'s
`country`, shown by its flag in the game's menu.

**The location's name is the route file's project title** (the KML document's name, e.g. "FR La Fauge"), and the
folder's name is that title as an id (`fr_la_fauge`). Renaming the location in the app (step 1) renames the folder
on the next Save, after you confirm: the stage ids (`fr_la_fauge_ss1` becomes `lozere_2026_ss1`), their data in
`data/`, its results in `out/`, the Stage IR ids that were the stage ids, and the saved route file move with it. A stage already installed
in the game stays there under its old name and is not updated any more: remove it there, then build and install it
again.

**Renaming a stage** (its code, e.g. SS1 to SS4, in step 1) works the same way on the next Save: `ss1.toml` becomes
`ss4.toml`, with its `ss1.*` files (pacenotes, art), its data, its Stage IR and its names in the file (`[stage]`,
`[event] code`).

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
