# La Fauge (France): three stages

| File | |
|---|---|
| [`la_fauge.kml`](la_fauge.kml) | the route file: one folder per stage, named by its code with the place as its description (`SS1` Maurines, `SS2` Fridefont, `SS3` Chambon) with the line `route`, its placemarks (start, splits, finish, stop, surface changes) and a `sideRoads` folder with the side roads |
| [`location.toml`](location.toml) | the location: `la_fauge`, "La Fauge", FR |
| [`ss1.toml`](ss1.toml), [`ss2.toml`](ss2.toml), [`ss3.toml`](ss3.toml) | the stages `la_fauge_ss1`, `_ss2`, `_ss3`, made from the route file and then refined in the app: centre line stretches drawn by hand (step 2) |
| [`ss2.pacenotes.json`](ss2.pacenotes.json) | SS2's pacenotes changed by hand (step 3) |

To use it, copy this folder to `locations/la_fauge/` ([examples/README.md](../README.md#using-one)), then build a
stage (`uv run acr-map-generator build la_fauge_ss1`) or open `locations/la_fauge/la_fauge.kml` in the app.

The stage files are a snapshot of the author's, for reference. Made again from the route file alone,

```
uv run acr-map-generator import-route --all examples/la_fauge/la_fauge.kml
```

writes `locations/la_fauge/ss1.toml` ... with the route, timing, surfaces and side roads, but not what was done
in the app afterwards (the hand-drawn centre line, the pacenote edits). Which field comes from where:
[docs/stage-format.md](../../docs/stage-format.md#who-fills-in-what).

## Licence

The stage files are CC BY-SA 4.0, as all stage definitions ([locations/LICENSE](../../locations/LICENSE)). The route
file was drawn in ACR Map Generator: the lines and points follow OpenStreetMap roads and IGN LiDAR data (terrain,
point cloud, aerial imagery), so it is © OpenStreetMap contributors, under the
[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), with data from © IGN (Etalab 2.0).
