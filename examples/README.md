# Examples

| File | |
|---|---|
| [`fr_la_fauge.kml`](fr_la_fauge.kml) | route file for three stages, one folder each (`SS1 Maurines`, `SS2`, `SS3`): the line `route`, its placemarks (start, splits, finish, stop, surface changes) and a `sideRoads` folder with the side roads |

Open it in the app, which shows every stage on the map (step 1) and builds them (step 2):

```
uv run --extra gui acr-map-generator-gui examples/fr_la_fauge.kml
```

or make the stage files from the command line:

```
uv run acr-map-generator import-route --all examples/fr_la_fauge.kml                                     # one per stage
uv run acr-map-generator import-route --pick "SS1 Maurines" lozere_maurines examples/fr_la_fauge.kml     # one stage
```

The second writes `[route]`, `[timing]`, `[junctions]`, `[source]` and the stage name and code of
[`stages/lozere_maurines.toml`](../stages/lozere_maurines.toml). `[location]`, `notes` and `length_km` were then
filled in by hand. Which field comes from where: [docs/stage-format.md](../docs/stage-format.md#who-fills-in-what).
How to draw such a file: the wiki page [Route files](https://github.com/icq4ever/ACRMapGenerator/wiki/Route-files).

It was drawn in ACR Map Generator: the lines and points follow OpenStreetMap roads and IGN LiDAR data (terrain,
point cloud, aerial imagery), so this file is © OpenStreetMap contributors,
under the [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), with data from © IGN (Etalab 2.0). A route
file you draw yourself over Google imagery should stay on your computer: only the stage file it produces goes into
the repository.
