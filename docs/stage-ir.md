# Stage IR export

The hand-off to ACR. A Stage IR is one folder per stage in the intermediate format defined by
[acr-extrastages](https://github.com/cherrymcgerry/acr-extrastages) (`docs/stage-ir.md` there, schema
`acrxs/stage-ir` version 2). acr-extrastages' builder (`acr-ref stage-build`) turns it into an ACR mod:
baked physics (ACR's car physics reads a pre-baked collision asset, not mesh collision), gameplay cell,
menu registration and pak.

```
uv run acr-map-generator build <stage>                     # includes the stage_ir step
uv run acr-map-generator stage-ir <stage>                  # every configured variant
uv run acr-map-generator stage-ir <stage> --fit-host       # one-off: longest section fitting the host level
uv run acr-map-generator stage-ir <stage> --from-m A --to-m B
```

Output: `<project>/<stage>/stage_ir/<id>/` (in the stage's folder) with `stage.json`, `collision.glb` and
`render/vista.glb`.

## What ACRMG writes

The builder reads (`StageBuild.Ir.Load`): `id`, `name`, `length_m`, `total_distance_m`, `centreline` with one gate
per point, `timing` (type, gate, distance), optional `triggers`, and `collision` {bounds, triangles, meshes}.

| Field | Source in ACRMG |
|---|---|
| frame | stage frame converted to x east, y up, z south (right-handed, metres, glTF convention), absolute elevation |
| `centreline`, `gates[]` | LiDAR centreline every 10 m (plus exact timing points). `left`/`right` from the measured width and crossfall; `right` = cross(forward, +Y), checked on export |
| `timing[]` | start (moved to a plain stretch, see below), two splits at thirds, finish |
| `respawn` | gate based (`method: gates`) |
| `collision.glb` | the terrain mesh (light spacing) within 250 m of the exported centreline, positions only, one primitive per surface code. Road is the route's band plus the road found as an area (side roads, junction corners, widenings: the surface step), each with its surface. With `[scenery]` ground cover, terrain triangles on bare rock are `GroundRock` (`PM_SurfaceRock`). With `[road_lines]` (on by default), the painted lines on the tarmac are `RoadLine` (`PM_SurfaceTarmacSmooth`); with `[roadside]`, the gravel strip along the road's edge is `VergeEdge` (`PM_SurfaceGravelHard`) and a concrete-lined ditch `DitchConcreteHard` (`PM_SurfaceTarmacSmooth`; `DitchConcrete`, `PM_SurfaceGravelHard`, with `ditch_concrete_hard = false`). With `[roundabouts]` (on by default), their marks are `RoadLine` too and a kerbed island's raised ground `Island` (`PM_SurfaceTarmacSmooth`) |
| `render/vista.glb` | distant scenery ring (when the `vista` step has run), listed in `render[]` as kind `vista` |
| `render/ground_bake/` | ground colour from aerial imagery (when the `imagery` step has run): `manifest.json` (schema `ground_bake/1`) and one BC1 DDS per tile. High tier 25 cm/px within 100 m of the road, low tier 1 m/px over the corridor; never finer than the imagery source (Sentinel-2: one 10 m/px tier, `low`; the manifest lists the tiers used). `stage.json` `ground_bake` has the summary |
| `pacenotes` | `null` for now (generated on the builder side from geometry) |
| `objects` | with `[roadside] enabled` ([stage-format.md](stage-format.md#roadside-optional-off-unless-enabled-prototype)): guardrail, parapet and retaining-wall pieces in the DR2 object layout (templates `acrmg_guardrail` / `acrmg_parapet` / `acrmg_retaining_wall`, each with one box shape; instances with a transform scaled along the piece; the guardrail's sloped ends are pieces tilted down into the ground), and rockfaces as the game's boulders (`acrmg_rockface_<mesh>`: `acr_render` {`mesh` a `/Game/Props/Nature/ForestBoulder...` mesh, `material` null, `lod` 0, `position` centring its plan}, a box collider `sStoneRough` / `PM_WallRock` 85 % of its bounds; instances turned about y and scaled uniformly). Meshes in `render/objects.glb`, one per template (a boulder's is its bounding box); the guardrail template also names the game's own mesh and material in `acr_render` (a fork extension), which the builder draws instead. `roadside.geojson` beside it is for checking only. `null` otherwise. The ditches are not objects: they are carved into the verge of `collision.glb` With `[scenery] enabled` (the same block, merged): trees, one template per game tree mesh (`acrmg_tree_<mesh>`: `acr_render` {`mesh` `/Game/Foliage/Trees/...`, `material` null = the mesh's own, `lod` 0}, a trunk cylinder `sSolidTreeLeafy` / `PM_WallWoodTreeTrunks`; instances turned about y and scaled uniformly), buildings, one template per game house (`acrmg_house_<mesh>`: `acr_render` {`mesh` a house of the game's stages, `material` null, `lod` 0, `position` centring it} and a box collider `sConcrete` / `PM_WallConcrete`; instances scaled per axis to the piece) or, where no house fits, `acrmg_building` (a unit box with its base at the origin, scaled to length x height x width), and ground cover: grass tufts, bushes and stones as decor templates (`acrmg_decor_<mesh>`: `"decor": true`, an `acr_render`, bodies with no shapes; drawn, never solid: a fork extension). `objects.scenery` says how many, what was left out (too far, too close, over the limit: the nearest the road kept, more of them when the builder places the game's meshes by reference, `by_reference`, read from its `config/visuals.toml`) and `mod_bytes`, about what they add to the installed stage (trees, houses, ground cover, total; ~200 bytes an instance by reference, its triangles copied). |
| `kerbs` | with `[roundabouts]`: the kerbs round the raised islands (kerbed splitter islands, central islands), `{lines: [{points: [[x, y, z], ...], closed: true}], height_m, note}`: each a closed line along the kerb's face to the road, IR frame, at the road's height just outside it, the island inside. The builder sweeps the game's island kerb along them (fork extension, `Visuals.Kerbs.cs`); `null` without roundabouts. The island's ground inside is raised `height_m` in `collision.glb`, so the car meets the kerb there |
| `contour` | with `[roundabouts]` near the route: the stage's limit, `{points: [[x, y, z], ...], closed: true, rings, note}`, IR frame, at the mesh's height: the builder's own (each gate's edges pushed 20 m out, its `ContourPush`, from the first gate's left round the same way) joined with every ring and its arms 15 m round them, traced on a 1 m grid. The builder lays its respawn walls (and its ContourSpline) along it instead of its own (fork extension); `null` otherwise |
| `triggers` | the stop zone when the stage file has a `[timing] stop`: one `VehicleBox` named `EndSequenceTriggerBox` (position, forward, `size_whl`); empty otherwise |

Surface codes and ACR physical materials (the table is `src/acr_map_generator/core/surfaces.py`). The mesh
material of a road stretch is `road_<surface>`. The surfaces the first stages used keep the DR2-style codes of
acr-extrastages `config/surface-map.toml`; every other surface uses its name as the code. The builder takes each
mesh's `acr_asset_path` from the IR, so it needs no table of its own for these.

| Mesh material | Code | ACR physical material |
|---|---|---|
| road_TarmacSmooth | `TSD+` | PM_SurfaceTarmacSmooth |
| road_GravelHard | `GD0+` | PM_SurfaceGravelHard |
| road_GravelFine | `GM0+` | PM_SurfaceGravelFine |
| road_<other surface>, e.g. road_SnowSweden | the name, e.g. `SnowSweden` | PM_Surface<name>, e.g. PM_SurfaceSnowSweden |
| verge | `DB0+` | PM_SurfaceGravelHard |
| terrain | `GRS+` | PM_SurfaceGrass |

Override per stage in `[export.stage_ir] surfaces`. The builder rejects materials that are not registered in ACR.

Extensions (ignored by the builder, kept for the record and later use):
- `structures`: bridged spans on the road.
- `surface_segments`: road surface per stretch, on the gate-distance scale and from the start line. `surface` is the
  ACR surface name (`TarmacSmooth`, `GravelHard`, `GravelFine`, ...).
- `surface_mix`: percent of the timed length per ACR menu category, e.g. `{"Tarmac": 76, "Gravel": 24}`.
- `location.surface`: the menu category (`[location] surface`, or the longest one).
- `validation`: max grade between gates, steep steps (> 20%), start-line grade and width, CCW ratio.

## Sections and variants

`[[export.stage_ir.variants]]` defines what to export: the full stage (`name = "full"`), a section
(`from_m`/`to_m`), or `fit_host = true`, the longest section whose gates fit the host level's safe region.
A section gets 80 m of run-up and 150 m of run-out on the real road.

## Building with acr-extrastages

```
generator (src/)                  builder (builder/, run from that folder)
build <stage> ──► <stage>/stage_ir/<id>/ ──► scripts/gen-ir-spec.ps1 -Ir <IR folder> -Id <AcrId>      → stage spec (.json)
                                 ──► mods/additive/build.ps1 -Stages <specs> -Prefix zz_acrmg  → zz_acrmg_* paks
                                 ──► scripts/install-ir-stages.ps1 -Prefix zz_acrmg            → game's ~mods
```

The building happens on the player's PC, because it needs the player's own copy of the game. The builder in
`builder/` is ACR Extra Stages, which upstream builds DiRT Rally 2.0 stages only. My fork
([icq4ever/acr-extrastages](https://github.com/icq4ever/acr-extrastages), included here as a git subtree) adds an IR
mode for IRs from other producers. A stage spec with `IrDir` is built without the DR2-only options, and
`scripts/gen-ir-spec.ps1` writes that spec from the IR's `stage.json`. `-Id` is the ACR row/package name: letters
and digits, starting with a letter (e.g. `AmgMurNoc01`). Stages from this producer go under `/Game/AcrMg` in
`zz_acrmg_*` containers, and install stacks their menu tables on top of other installed stage mods. Setup, options
and install: [builder/docs/ir-stages.md](../builder/docs/ir-stages.md), [builder/docs/other-mods.md](../builder/docs/other-mods.md).

Status (2026-11-15): the Muracciole–Noceta 10.6 km section builds as `AmgMurNoc01` with all offline checks passing.
The menu shows location "Corsica" (France flag, Tarmac), the IR name, 10.58 km, elevations 561–910 m and
generated route map / height profile. It is installed and drove start to finish in game with pacenotes.

### The producer contract

The authoritative contract is [builder/docs/stage-ir.md](../builder/docs/stage-ir.md#irs-from-other-producers-no-dr2-data),
section **"IRs from other producers (no DR2 data)"**.
Summary for this producer:

| IR key | Used for | ACRMG writes |
|---|---|---|
| `schema`, `version` | must be `acrxs/stage-ir`, ≥ 2 | yes |
| `name` | track and stage name in the menu | `[stage] name` (+ section range) |
| `length_m` | menu length | yes |
| `coordinates`, `y` | placement; `y` is **absolute elevation** for the menu's min / max / start elevation | yes |
| `centreline`, `gates`, `timing` | placement, splines, start / splits / finish, respawn, menu maps and height profile | yes (start / splits / finish from `[timing]` when set) |
| `triggers[]` `EndSequenceTrigger*` | stop zone, stop marshal and post-race camera; without it they go at the host's distance after the finish | from `[timing] stop` |
| `collision` + `collision.glb`, `surfaces[]` | physics ground; material names are surface codes mapped to `PM_*` | yes |
| `location.name` | menu location: the text before the first comma ("Corsica, FR" → "Corsica") | `[location] name` as written (the country is `location.country`, shown by its flag); was `"<name>, <country>"` |
| `location.country` | flag (ISO 3166 alpha-2) | yes |
| `surface_segments[]` | the longest `surface` picks the menu surface and the vanilla location copied for it | yes (an ACRMG extension) |
| `sources.attribution[]` | the location's info-box text ("Corsica. Built from …") | from the manifest |
| `sources.credit` | appended to the info box ("… Made with ACR Map Generator.") | yes |
| `render/vista.glb` | distant terrain ring | when the `vista` step ran |
| `render/ground_bake/manifest.json` | ground colour tiles on the collision ground (fork extension) | when the `imagery` step ran |
| `pacenotes.tokens[]` | co-driver calls (format below); **without them the stage has no calls** | yes (from the centreline) |
| `objects` + `render/objects.glb` | box colliders (`PM_WallMetalGuardrail`, `PM_WallRock`) and the drawn pieces: a template's `acr_render` {`mesh`, `material`, `transform`} is drawn with that game mesh and material (the guardrails: `SM_MetalGuardrailASimpleCenter`, `MI_MetalGuardrailA`), the rest with game textures by wall class (`builder/config/visuals.toml` `object_<class>_texture`) | with `[roadside]` or `[scenery] enabled` |

Ignored by the build (kept for ACRMG's own use): `structures`, `links`, `validation`, `surface_mix`, `sources` beyond
`attribution`, `location.id` / `surface` / `archive` / `route_index`.

### Pacenotes format

`pacenotes.tokens[]`, one object per call, in driving order:

| field | meaning |
|---|---|
| `call`, `subcall` | ordering: `call` increases along the route, `subcall` orders the parts of one call (from 1) |
| `gate_distance` | where the call is read, on the **`gates[].distance` scale** (not from the start line), typically 50–150 m before the corner |
| `kind` | `corner`, `note`, `distance` or `finish`. A `note` is words alone with no corner (`pre` / `extras`, e.g. "caution, jump", "keep middle"), added by hand; it has the span fields and may carry a `link`, but no `direction`, `severity` or `modifiers`. The builder writes it as a row of its words at its span |
| `direction`, `severity` | corners: `left` / `right`; `"6"` (fastest) … `"1"`, `"square"`, `"hairpin"` |
| `distance_call_m` | distances: the spoken distance (20 / 30 become "And", 40+ become DistNN) |
| `pre` | corners, optional: words the co-driver says before the corner (`Caution`, `Brake`, `HeavyBrake`, `Handbrake`, as in the game's own stages); `extras` then holds the words after it, the corner's shape first. The builder writes them before the corner, after the conjunction ("Into Caution Right3") |
| `link` | corners, optional: the conjunction chosen for this corner after the one before it in its call (`into` / `and`); the builder says it instead of its own rule (`[conjunction]` in `config/pacenote-map.toml`) |
| `modifiers` | optional, after the corner in this order: `plus` / `minus`, its length (`short`, `long`, `very_long`), how it changes (`tightens`, `tightens_late`, `opens`, `opens_late`, `tighten1`..`tighten5`, then `late` for "tightens two late"), then a cut (`dont_cut`, `cut`, `small_cut`, `big_cut`, `cut_in`); the builder's `config/pacenote-map.toml` maps them |
| `distance_m` | optional, metres from the start line (report only) |
| `corner_start_gate`, `corner_end_gate` | corners: the corner's span on the gate scale. The fork places the row there instead of searching the geometry; without them it walks the road from the read point |
| `extras` | corners, optional: more of the game's co-driver words after the corner (`DT_PacenoteTokens_EA` row names, from `[[pacenotes.edits]] extras`). The builder writes them as they are, after the corner's modifiers ("Right3 Tightens OverCrest") |
| `corner_start_m`, `corner_end_m`, `angle`, `min_radius_m` | corners: the same span from the start line, and the measured turn and radius (report only) |

Without spans, the builder finds each corner by walking the built road from the read point. A corner it doesn't see
then shifts every later call by one bend (seen on SS8). With the spans, each corner row is placed exactly.

### Menu images (planned)

Optional files the builder will pick up when present (any size, cover-cropped): `menu/logo.png` (location plate,
485 × 218, transparent), `menu/tile.png` (portrait location tile, 406 × 737), `menu/art.png` (landscape ≥ 1920 × 1080,
no text near the edges; cropped to backdrop, banner and lobby thumbnail). Stages sharing a location should ship the
same logo and tile. Where they come from in this repository: [menu-images.md](menu-images.md).

### Constraints

- The host level is Hafren South. Its physics world is 2.75 × 3.0 km in plan and only **229 m high**. Mountain
  stages exceed that height regardless of length, so the builder always runs with `--bounds 1` (enlarged world).
  It worked in game for the 10.6 km Muracciole section, whose world was enlarged to ~2.9 × 4.7 km × 775 m.
- Visual budget: the builder also draws the visible ground from `collision.glb`, with a 3 M triangle limit per
  stage. That is why the IR uses the lighter mesh spacing (SS8 full: 2.16 M + 0.32 M vista).
- Known limitation: the builder lays respawn walls by reusing the host's ~830 wall pieces. That covers only part
  of a long stage's contour (12 of 33 km on the full SS8).

Verified so far with upstream commit `387a4db` (0.1.0-beta.1) through an external wrapper. The fork's IR mode replaces
that wrapper.

## Start line rule

ACR's start procedure did not trigger on a start placed in a 20° bend on a 4.3 m road; later starts without these
conditions worked. A `start` placemark is used where it is (with a warning when the road is not plain); without one,
the export moves the start forward to the first spot with 30 m of straight (≤ 0.75 m off the 60 m chord), level (< 5%), wide (≥ 4.5 m) road on
either side, after at least 80 m of run-up. SS8: full stage start 0 → 210 m; section start 5150 → 5370 m.
