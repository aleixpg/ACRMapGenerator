# Route import

`import-route` writes a stage's route, timing points and surface changes from a route file, so you don't have to
pick coordinates by hand. How to draw the file (lines, placemark names) is on the wiki page
[Route files](https://github.com/icq4ever/ACRMapGenerator/wiki/Route-files). The stage file it writes is described
in [stage-format.md](stage-format.md), with an example from route file to stage file
([`examples/lozere_maurines.kml`](../examples/lozere_maurines.kml) → [`stages/lozere_maurines.toml`](../stages/lozere_maurines.toml)).

```
uv run acr-map-generator import-route my_stage rally.kml --pick SS1    # new stage from the template, or update one
uv run acr-map-generator import-route my_stage rally.kml --pick SS1 --dry-run   # print the stage file, write nothing
uv run acr-map-generator build my_stage --to route                    # the route step re-checks the waypoints
```

## Formats

| Format | Read | Typical source |
|---|---|---|
| GPX (`.gpx`) | tracks (`trk`/`trkseg`), routes (`rte`), waypoints (`wpt`) | BRouter, GraphHopper, Komoot, Garmin, Strava, a GPS recording |
| KML (`.kml`) | `LineString`, `gx:Track`, `Point`, also inside `MultiGeometry` and folders | Google Earth, Google My Maps, uMap |
| KMZ (`.kmz`) | the KML inside (`doc.kml`, else the top-level `.kml`) | Google Earth, Google My Maps |
| GeoJSON (`.geojson`, `.json`) | `LineString`, `MultiLineString`, `Point`, `GeometryCollection` | uMap, geojson.io, overpass turbo, QGIS |

GeoJSON must be WGS84 lon/lat (RFC 7946). A file in another CRS is refused. Heights, timestamps, descriptions and
styles are ignored. Files over 64 MB are refused.

## Lines and placemarks

- **Every line is a stage**, drawn in driving order from where the road begins (the **line start**, 80+ m before the
  start line) to past the stop (the **line end**). Its name is `<stage code> <place>`, e.g. `SS1 Maurines`.
- With several lines, choose one with `--pick` (stage code such as `SS1`, the full name, or the 1-based number
  from the list the command prints). Parts of one GPX track or GeoJSON MultiLineString are joined (within 50 m;
  a part drawn the other way is flipped).
- **Placemarks** belong to the line whose stage code they start with: `SS1 start`, `SS1 TarmacSmooth`. When the file has
  one line, names without the code count too. Every word after the code must be one of these (case does not
  matter):

  | Words | Meaning |
  |---|---|
  | `start`, `ss` (`départ`) | start line |
  | `split` | split (none or two) |
  | `finish`, `ff` (`arrivée`) | flying finish |
  | `stop`, `stop control` | stop zone |
  | `TarmacSmooth` | tarmac from here on |
  | `GravelHard` | hard gravel from here on |
  | `GravelFine` | loose gravel from here on |

  Surface names are exactly the stage file's (ACR's physical materials); there are no aliases such as `tarmac` or
  `loose`.

  A timing word and a surface word can share a name (`SS1 start GravelHard`). Other placemarks are listed as
  "not used" and ignored, so notes on the map are fine.
- **No line, or `--points`:** the points in file order are the route (start, via points, finish). The roads
  between them are the shortest, so put a point wherever the route could go two ways.
- `--reverse` drives the line the other way. Surface placemarks mean "from here on" in the drawn direction, so a
  reversed stage usually needs its own placemarks.

## What it does

1. **Roads.** OSM roads around the line (1 km margin, or the stage's `[terrain] margin`) are fetched from Overpass
   into `data/<stage>/import/`. `--roads <file.geojson>` uses a file instead (OSM roads in the working CRS, e.g.
   `data/<stage>/roads/overpass.geojson`).
2. **Matching.** The line is matched to the road graph. Each road costs its length, plus more the further it is
   from the line, and the route passes the road node nearest the line every 1 km. Roads more than 150 m from the
   line are not used. Short out-and-back spurs are removed.
3. **Roads list.** The OSM `ref`s the route follows for at least 100 m become `route.roads`, in order.
4. **Waypoints.** The line start and end, plus the fewest extra road nodes that make the route step's router
   (`process/route.py`, same graph, same costs) give exactly the matched route. They are read back at the precision
   they are written (7 decimals) and routed again as a check.
5. **Placemarks.** Each one is projected onto the matched route and checked (below). Timing points go to
   `[timing]`. A surface placemark within 25 m of the line start sets `route.surface`. Without one, `--surface`
   (default `GravelHard`) does. The others become `[[route.surfaces]]`. The stage file stores the points on the
   OSM route, not where they were drawn.
6. **Stage file.** `[route]` (with its waypoints and surfaces), `[timing]` and `[source]` are replaced, together
   with the comments right above them. The `length_km` line and the rest of the file are kept. If
   `stages/<id>.toml` doesn't exist it is made from the template: `[stage] name` and `title` and `[event] code`
   come from the line name; the working CRS is Lambert-93 in France and the UTM zone elsewhere (or `--crs`); the
   other TODOs are left for you.

It prints how close the line is to the matched route (95th percentile and maximum), the lengths, the roads in order
with their km, the waypoints and each placemark with its distance along the route. It also writes two check views
to `data/<stage>/import/`, also with `--dry-run`:

- `route.png`: OSM roads (grey), the line (red dashes), the matched route (blue), the waypoints (numbered) and the
  placemarks (timing blue, splits red, surfaces amber). No terrain needed.
- `route.html`: the same on OpenStreetMap tiles, to open in a browser (the browser loads the tiles).

## Checks

The import stops when:

- a placemark is more than **30 m** from the route;
- the timing placemarks are out of order: start < split < split < finish < stop;
- there is less than **80 m** of road before `start`, less than **15 m** after `stop`, or less than **150 m** after
  `finish` when there is no `stop`;
- `start`, `finish` or `stop` appears twice, or there is exactly one `split`.

It warns about surface stretches shorter than 50 m and a surface placemark that repeats the surface before it.
The build checks the same things on the LiDAR centreline, and moves the start forward to a straight, level spot.

Other things to look at:

- **Line far from the route** (`<-- the trace leaves the OSM roads`): the line runs where OSM has no road, or the
  match took a parallel road. Look at the "along" line and the check views.
- **Line start or end far from a road node:** the stage starts or ends mid-way along a long OSM segment. The
  waypoint is the nearest node.
- **Disconnected roads:** an OSM gap (missing link, a barrier mapped as a break) near the line. Fix OSM, or use
  `--points`.
- **U-turns:** a stage that turns back on the same road is folded into one pass (the out-and-back removal).

## Where route files may come from

The line only picks roads and the placemarks only mark positions on them. Neither is stored: the stage file gets
OSM road nodes (ODbL), road refs and points on the OSM route, and the road geometry comes from LiDAR. So a route
file may come from any source, including one drawn on Google Maps, as long as you only use it here.

Don't commit route files to `stages/` (CC BY-SA 4.0) unless you made them yourself or their source allows it
(e.g. your own GPS recording, or OSM-based routing output, which is ODbL). Google Maps data can't be
redistributed. Put the page the route came from in `[[links]]`, as for any reference.

## Not yet

- `--all` (every stage of a file at once) and assigning placemarks by KML folder.
- Google My Maps share links (fetching the map's KML export directly).
- FIT and TCX files. Export GPX from the device software instead.
