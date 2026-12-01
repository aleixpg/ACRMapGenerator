# Examples

Each example is a location folder, laid out as in [`locations/`](../locations/README.md): its `location.toml`,
its stage files and what belongs to them, and the route file they were made from.

| Example | |
|---|---|
| [`fr_la_fauge/`](fr_la_fauge/README.md) | La Fauge, France: three stages (SS1 Maurines, SS2, SS3) with timing points, surface tags, side roads, centre line stretches drawn by hand and pacenote edits; the route file |
| [`corsica/`](corsica/README.md) | Corsica: Tour de Corse 1998 SS8 Muracciole – Noceta, 16.3 km of tarmac, the first stage built and driven in the game (waypoints placed by hand, no route file) |

## Using one

Copy the example's folder into `locations/` and work on it there; the app and the build read `locations/`, not
`examples/`:

```
cp -r examples/fr_la_fauge locations/            # Windows: xcopy /e /i examples\fr_la_fauge locations\fr_la_fauge
uv run acr-map-generator list                    # fr_la_fauge_ss1, fr_la_fauge_ss2, fr_la_fauge_ss3
uv run acr-map-generator build fr_la_fauge_ss1
```

or open it in the app (`uv run --extra gui acr-map-generator-gui locations/fr_la_fauge`: the route file in the folder).
The examples are snapshots for reference: what you change in `locations/` stays there.

## Adding one

An example is a location you share: copy its folder from `locations/` to `examples/`, leave out what is yours only
(`*.pacenotes.~draft.json`, named pacenote versions you don't mean to share), and add a `README.md` that says what it
is and its licence. Stage files are CC BY-SA 4.0. A route file you draw yourself over Google imagery should stay on
your computer; examples here are drawn over open data (OpenStreetMap, IGN). How to draw a route file: the wiki page
[Route files](https://github.com/icq4ever/ACRMapGenerator/wiki/Route-files).
