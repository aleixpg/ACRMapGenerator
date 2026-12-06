# Roadmap

ACR Map Generator turns open geodata (LiDAR, OpenStreetMap, aerial imagery) into Assetto Corsa Rally stages. The
plan is one desktop app that takes a stage from a route drawn on a map to the game, in six steps:

```
(1) Route ── (2) Pacenotes ── (3) Menu ── (4) Terrain ── (5) Build ── (6) Install
```

Each step also has a command-line form, so stages can be made and rebuilt without the app.

## Done

- **Data pipeline.** IGN LiDAR HD terrain, OSM roads and IGN aerial imagery as pluggable providers per data kind, a
  provenance manifest, a fingerprinted `build` that only reruns what changed (`status`, `list`).
- **Road from LiDAR.** The stage's line is the road (drawn along OSM, refined by hand); its width, crossfall, height
  and bridges are measured on the LiDAR terrain, whose own road-bed search (Viterbi over DTM cross-sections) is a
  suggestion to refine by; a road-adaptive, crack-free terrain mesh around it.
- **Stage IR** for the builder: sections and variants, start rule, timing, surfaces, distant scenery, ground colour
  from aerial imagery, pacenotes calibrated on the stock tarmac stages.
- **Builder in the repository** (`builder/`, a fork of ACR Extra Stages): builds a Stage IR into an ACR mod with its
  own menu entry, installed next to other stage mods.
- **In game.** Tour de Corse 1998 SS8 (10.6 km section) built and driven start to finish (2026-11-15).
- **Stage file format** `acrmg/stage` v1, modelled on the game's tables ([stage-format.md](stage-format.md)).
- **Route files** (KML, KMZ, GPX, GeoJSON): one file is a location, one folder a stage; placemarks for start,
  splits, finish, stop and surface changes; `import-route --all` ([route-import.md](route-import.md)).
- **Surfaces** from the game's own physical materials (wiki: Surfaces); without surface placemarks they come from
  OSM's tags.

## Now: the app

| Step | What it does | State |
|---|---|---|
| **1. Route** | Draw stages on the map (clicks joined along the roads) or make a project from a route file; start / splits / finish / stop, surfaces and side roads; Fetch the data around each line and refine the line over LiDAR and aerial imagery; save the project (each stage's route file). | done (0.4.0) |
| **2. Pacenotes** | The co-driver's calls computed from the fetched centre line, on the map: change, add or remove calls, words only a person knows (caution, jump, over crest), surface calls; saved under a name; drive the stage top-down or in 3D with the calls (3D builds the Stage IR first when needed). | done |
| **3. Menu** | Location logo and tile, stage artwork, descriptions and credits ([menu-images.md](menu-images.md)). The build already makes the menu images; no app step yet. | planned |
| **4. Terrain** | Per stage the road's game material, and the guardrails, ditches and walls beside the road: placed by rules on the LiDAR terrain, then moved, added or removed on the map (over the map, the terrain shaded or the last build in 3D). | done |
| **5. Build** | The Stage IR per stage with progress; surface and Stage IR on the map, a 3D view. | done |
| **6. Install** | Build the mod with the builder and install it (per stage or all, uninstall, check); what the builder needs, with the mappings and the host level made from the app; per stage installed / out of date; listed in the menu under the project's name, with the sun of the stage's own place. | done |

Then: a Windows download (zip) on GitHub Releases, so the app runs without installing Python.

## Next

- **More stages from the same roads:** reverse variants (the same road driven the other way) and stage families
  (stages sharing roads, terrain fetched once).
- **Road realism:** side-road stubs at junctions, verge material from aerial imagery and land cover (grass beside
  tarmac, gravel at tracks and lay-bys), track limits from the measured road edges, bridge decks and railings.
- **Visual detail:** trees from the canopy height model (the biggest gap), imagery on the distant scenery, buildings
  in villages.
- **Sharing:** `release <id>`, a versioned zip per stage (Stage IR, stage file, attribution, licence).
- **Stage quality report** per build: length and elevation against the reference, width, low-confidence stretches,
  bridges, map thumbnails.

## Later

- **More countries**, in this order: Spain / Catalunya, Wales, Finland, Estonia (see
  [data-sources.md](data-sources.md)), and a global fallback (Copernicus GLO-30) marked as lower quality.
- **Own LiDAR capture** for places without open data, as local data providers
  ([architecture.md](architecture.md#local-and-own-data-planned)).
- **A shared catalogue** of stages.
- **The app's stack.** For now the app is Python with a web UI loosely put on top (pywebview), chosen to develop
  quickly. It needs reworking later: a cleaner UI (a component framework, one map engine for 2D and 3D), and the
  heavy steps (point cloud, centre line, meshes) in Rust, possibly the whole app in the end (Tauri, keeping the web
  UI).
