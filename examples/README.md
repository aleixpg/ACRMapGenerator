# Examples

Each example is a project, laid out as the app keeps one ([docs/projects.md](../docs/projects.md)): its project file
`<location>.acrmg`, its route file `<location>.acrmg.kml`, and one folder per stage with the stage file and what
belongs to it.

| Example | |
|---|---|
| [`la_fauge/`](la_fauge/README.md) | La Fauge, France: three stages (SS1 Maurines, SS2 Fridefont, SS3 Chambon) with timing points, surface tags, side roads, centre line stretches drawn by hand and pacenote edits; the route file |
| [`corsica/`](corsica/README.md) | Corsica: Tour de Corse 1998 SS8 Muracciole – Noceta, 16.3 km of tarmac, the first stage built and driven in the game (waypoints placed by hand, no route file) |

## Using one

Copy the example's folder into your projects folder (by default `ACR Map Generator` in your user folder on Windows,
in `Documents` on Linux and macOS; the app's Settings shows where yours is), then open its `.acrmg` file in the app, or build from the command line:

```
cp -r examples/la_fauge ~/Documents/"ACR Map Generator"/   # Windows: xcopy /e /i examples\la_fauge "%USERPROFILE%\ACR Map Generator\la_fauge"
uv run acr-map-generator list                      # la_fauge_ss1, la_fauge_ss2, la_fauge_ss3
uv run acr-map-generator build la_fauge_ss1
```

The examples are snapshots for reference: what you change in your copy stays there. Opening an example's `.acrmg`
straight from `examples/` works too, but then the builds and your edits land in the repository's folder.

## Adding one

An example is a project you share: copy its folder to `examples/`, leaving out what is yours only or made again by
the app (the stages' `build/` and `stage_ir/`, `_draw/`, `.manifest.json`, `*.pacenotes.~draft.json`, named pacenote
versions you don't mean to share), and add a `README.md` that says what it is and its licence. Stage files are
CC BY-SA 4.0. A route file you draw yourself over Google imagery should stay on your computer; examples here are
drawn over open data (OpenStreetMap, IGN). How to draw a route file: the wiki page
[Route files](https://github.com/icq4ever/ACRMapGenerator/wiki/Route-files).
