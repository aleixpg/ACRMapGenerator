# La Fauge (France): three stages

| File | |
|---|---|
| [`la_fauge.acrmg`](la_fauge.acrmg) | the project file: the location `la_fauge`, "La Fauge", FR |
| [`la_fauge.acrmg.kml`](la_fauge.acrmg.kml) | the route file: one folder per stage, named by its code with the place as its description (`SS1` Maurines, `SS2` Fridefont, `SS3` Chambon) with the line `route`, its placemarks (start, splits, finish, stop, surface changes) and a `sideRoads` folder with the side roads |
| [`ss1/ss1.toml`](ss1/ss1.toml), [`ss2/ss2.toml`](ss2/ss2.toml), [`ss3/ss3.toml`](ss3/ss3.toml) | the stages `la_fauge_ss1`, `_ss2`, `_ss3`, made from the route file and then refined in the app: centre line stretches drawn by hand (step 2) |
| [`ss2/ss2.pacenotes.json`](ss2/ss2.pacenotes.json) | SS2's pacenotes changed by hand (step 3) |

To use it, copy this folder into your projects folder ([examples/README.md](../README.md#using-one)), then open
`la_fauge.acrmg` in the app or build a stage (`uv run acr-map-generator build la_fauge_ss1`).

The stage files are a snapshot of the author's, for reference. Made again from the route file alone (in the app:
Import), they have the route, timing, surfaces and side roads, but not what was done in the app afterwards (the
hand-drawn centre line, the pacenote edits). Which field comes from where:
[docs/stage-format.md](../../docs/stage-format.md#who-fills-in-what).

## Licence

The stage files are CC BY-SA 4.0, as all stage definitions ([locations/LICENSE](../../locations/LICENSE)). The route
file was drawn in ACR Map Generator: the lines and points follow OpenStreetMap roads and IGN LiDAR data (terrain,
point cloud, aerial imagery), so it is © OpenStreetMap contributors, under the
[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), with data from © IGN (Etalab 2.0).
