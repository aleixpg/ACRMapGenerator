# Examples

| File | |
|---|---|
| [`lozere_maurines.kml`](lozere_maurines.kml) | route file for one stage, line `SS1 Maurines` with its placemarks, in the structure a Google Earth (web) export has |

From the route file to the stage file:

```
uv run acr-map-generator import-route lozere_maurines examples/lozere_maurines.kml
```

writes `[route]`, `[timing]`, `[source]` and the stage name and code of
[`stages/lozere_maurines.toml`](../stages/lozere_maurines.toml). `[location]`, `notes` and `length_km` were then
filled in by hand. Which field comes from where: [docs/stage-format.md](../docs/stage-format.md#who-fills-in-what).
How to draw such a file: the wiki page [Route files](https://github.com/icq4ever/ACRMapGenerator/wiki/Route-files).

The line and the points follow OpenStreetMap roads, so these files are © OpenStreetMap contributors, under the
[ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/). A route file you draw yourself over Google imagery
should stay on your computer: only the stage file it produces goes into the repository.
