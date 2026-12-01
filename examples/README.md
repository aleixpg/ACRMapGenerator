# Examples

| File | |
|---|---|
| [`fr_la_fauge.kml`](fr_la_fauge.kml) | route file for three stages, one folder each (`SS1 Maurines`, `SS2`, `SS3`): the line `route`, its placemarks (start, splits, finish, stop, surface changes) and a `sideRoads` folder with the side roads |
| [`stages/`](stages/) | the three stage files made from it (`fr_la_fauge_ss1.toml`, `ss2`, `ss3`) and SS2's pacenote edits (`fr_la_fauge_ss2.pacenotes.json`), for reference |

Open it in the app, which shows every stage on the map (step 1) and builds them (step 2):

```
uv run --extra gui acr-map-generator-gui examples/fr_la_fauge.kml
```

or make the stage files from the command line:

```
uv run acr-map-generator import-route --all examples/fr_la_fauge.kml     # stages/fr_la_fauge_ss1.toml, ss2, ss3
```

That writes the location, `[route]`, `[timing]`, `[junctions]`, `[source]` and the stage name and code of each
into `stages/`, where the app and the build work.

[`stages/`](stages/) here holds those stage files as the author has them, for reference: they also hold what was
done in the app after the import, the centre line stretches drawn by hand (step 2) and, for SS2, the pacenotes
changed by hand (step 3). They are a snapshot, not the author's working files, and the app does not read them from
here. To build one as it is, copy it (and SS2's `.pacenotes.json`) into `stages/`; that replaces a stage file of the
same name there. Which field comes from where: [docs/stage-format.md](../docs/stage-format.md#who-fills-in-what).
How to draw such a file: the wiki page [Route files](https://github.com/icq4ever/ACRMapGenerator/wiki/Route-files).

The stage files are CC BY-SA 4.0, as all stage definitions ([stages/LICENSE](../stages/LICENSE)). The route file
was drawn in ACR Map Generator: the lines and points follow OpenStreetMap roads and IGN LiDAR data (terrain,
point cloud, aerial imagery), so this file is © OpenStreetMap contributors,
under the [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/), with data from © IGN (Etalab 2.0). A route
file you draw yourself over Google imagery should stay on your computer: only the stage file it produces goes into
the repository.
