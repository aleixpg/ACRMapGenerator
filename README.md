<img src="assets/icon/acrmg.svg" alt="" width="96" align="right">

# ACR Map Generator

**English** | [한국어](README.ko.md)

Builds rally stages for **Assetto Corsa Rally** from open geodata: airborne LiDAR terrain and
OpenStreetMap roads.

[![The app's Pacenotes step: the co-driver's calls played along a stage on the map, the next calls as cards on the right, the stage's height below](docs/media/app-step3-play.jpg)](docs/media/app-step3-play.jpg)

*The app, Pacenotes: the co-driver's calls played along SS2 of the La Fauge example, the next ones as cards, the height
profile below. Map © OpenStreetMap contributors. More: [Screenshots](https://github.com/icq4ever/ACRMapGenerator/wiki/Screenshots).*

```
open data (LiDAR, OSM) ──► generator ──► Stage IR ──► builder ──► ACR stage mod ──► installed next to other stage mods
                           (src/)                     (builder/)
```

One repository takes a real road all the way into the game. The **generator** (`src/`, Python) produces road
geometry, physics ground, gates, timing and distant scenery from open data, written as a **Stage IR**. The
**builder** (`builder/`) builds the IR into an ACR stage mod with its own menu entry and installs it alongside other
stage mods. The builder is a fork of [ACR Extra Stages](https://github.com/cherrymcgerry/acr-extrastages) by
cherrymcgerry, included as a git subtree (see [Building into ACR](#building-into-acr)).

The generator uses only open data and never reads or writes game files. The builder runs on your PC with your own
copy of the game. No game files are part of this repository.

> Early stage. One stage (Muracciole – Noceta, Corsica, 16.5 km) has been built and driven in game.
> Visual detail (ground textures, trees, buildings) is not done yet.

This project is developed with the help of AI coding assistants. Every change is reviewed by the maintainer.

## Requirements

- [uv](https://docs.astral.sh/uv/) (installs Python 3.12 and the dependencies on first run)
- The app runs on Windows and Linux (on Linux, `--extra gui` brings Qt WebEngine and Piper for the co-driver's voice
  in Drive; its voices: `uv run --extra gui acr-map-generator tts-voice`)
- To build into ACR (builder): Windows, your own copy of Assetto Corsa Rally, [.NET 10 SDK](https://dotnet.microsoft.com/),
  [PowerShell 7](https://github.com/PowerShell/PowerShell), [Rust](https://rustup.rs/) (for retoc and the mappings
  tool) and git. The builder's work folder must be on the game's drive (see below).

## Quick start

```
uv run acr-map-generator import-route --all rally.kml   # stage files from a KML/KMZ/GPX/GeoJSON route
#   or copy an example into the projects folder (examples/README.md), or: new <id> (a stage file from the template)
uv run acr-map-generator list                     # all stages, by id: <location>_<stage>, e.g. rally_ss1
uv run acr-map-generator validate rally_ss1       # check a stage file (fill in any TODOs: docs/stage-format.md)
uv run acr-map-generator build rally_ss1          # download data and run every step
uv run acr-map-generator status rally_ss1         # what is built, what is out of date
```

Your stages live in projects, one folder per location, in the projects folder (by default `ACR Map Generator\Projects`
in your user folder; outside the source tree, so they stay yours): [docs/projects.md](docs/projects.md).

### The app

A window instead of the command line (work in progress): `uv run --extra gui acr-map-generator-gui [project]`.
It works on a project, all the stages of a location, in seven steps (to try it: the project `examples/la_fauge/`, three
stages in France, see [examples/](examples/README.md)):

1. **Route.** Make a new project, empty (then find the place on the map, Ctrl+F, right-click the location: New stage,
   and draw it on the map, clicks joined along the roads) or from a route file (KML, KMZ, GPX, GeoJSON), or open one. Set start, splits, finish, stop, surface changes and
   side roads over OpenStreetMap or aerial imagery (IGN in France, the country's own in some others, Sentinel-2
   satellite elsewhere). A stage's place (its menu name) is typed or picked from Suggest (the villages at its start
   and finish). Save (Ctrl+S), in the project bar over every step, writes each stage's route into the project
   (`<stage>/<stage>.route.geojson`) with the changes made in Terrain and Pacenotes, which wait for it until then; a
   route file a project is made from is only read. Fetch gets each stage's data around its line (terrain, OSM roads, canopy, point cloud, aerial imagery)
   and measures the line on it: the LiDAR suggestion and the stretches to check are listed, and the LiDAR views show
   on the map. The road's edges (its width) come from the aerial imagery where the road shows there, else from the
   terrain (`[route] edges_from_imagery = false`: the terrain's only); W shows them and lets each side be drawn by hand (points to drag, a smooth curve; Save keeps it). Data is downloaded only for a stage with none yet, or where its line moved more than 10 m (red dashes
   on the map). The line is then refined over them (L): vertices moved by hand, joined by smooth curves; a point not refined yet (light red) is rounded with a double-click. Export KML writes
   all the location's stages (lines and placemarks, no side roads) as one KML to share (Google Earth, My Maps); New
   project from a route file makes a project of it again.
2. **Terrain.** Per stage, the road's surfaces along the route (Detect suggests the stretches from OSM's tags; then
   each stretch's surface is picked and each change dragged along the road, added or removed: the route's surface
   placemarks, as in Route), the road's look in the game per surface kind (the asphalts, gravels and snow of the
   game's own stages), the ground's look, the trees and buildings, and the ditches, walls and rockfaces beside the
   road, a row each: Place by terrain puts that kind by rules on the LiDAR terrain (after Fetch), the map's Roadside
   tools add one by hand (two clicks, on its side of the road), Clear takes the kind off; on the map an end is dragged
   along the road to move one, right-click removes one, Ctrl+Z undoes. What is on the map is what is built. Save keeps
   them, with the rest of the project. Under them: the map, the LiDAR terrain shaded (where the cuts, banks and drops
   are), the canopy, the point cloud or the last build (Stage IR, surface, 3D), with the stage's side roads (edited in
   Route).
3. **Props.** What stands along the road: the guardrails and parapets, in rows as in Terrain (Place by terrain,
   Clear), and wire and wooden fences and the rally day's crowd barriers, placed by hand, on the same map; Terrain's kinds are drawn
   faintly there, and Props' in Terrain. On the map one button per set (Road lines, Rally lines for now) places the
   kind used last; its ▾ picks another.
4. **Pacenotes.** The co-driver's calls computed from the centre line (once fetched), on the map and a height
   timeline: change, add or remove calls, add words only a person knows (caution, jump, over crest), or a call of
   words alone. Save keeps them with the rest of the project, Keep as version under a name too; Build puts them in
   the Stage IR. 3D and Drive build the stage's Stage IR first
   when it has none or its line changed (asked; about 30 s).
5. **Menu** (coming later).
6. **Build.** Writes the stage files and builds each stage with progress; Update reruns only what is out of date.
   The LiDAR terrain, point cloud, canopy height, road surface and Stage IR show on the map, with a 3D view and the
   elevation profile. The line can be refined there too, and the surface tags moved along it.
7. **Install.** Builds each stage's ACR mod from its Stage IR with the bundled builder and installs it in the game,
   next to the other stage mods (Install or Remove on a stage's row, Install all, Uninstall all; a few minutes a stage, with the game closed).
   It lists what the builder needs (the game's folder, PowerShell 7, the .NET 10 SDK, retoc and acr-mappings, the
   mappings of your game build, the host level extracted from the game) and makes the last two itself; the game's
   folder and the builder's work folder, which must be on the game's drive, are chosen in Settings. Per stage: not
   installed, installed or out of date (its Stage IR built again since, with a
   different result). In the game's menu the stages are listed
   under the project's name, with the sun of the stage's own place. See [Building into ACR](#building-into-acr) for the one-time
   setup.

In Pacenotes, Drive runs the stage in 3D with the calls ahead and a co-driver reading them: a Windows voice (on Linux a
[Piper](https://github.com/OHF-Voice/piper1-gpl) voice, fetched with `tts-voice`), or the game's own co-driver once
extracted from your install (needs the .NET SDK; the recordings stay on your machine, in the app data folder's `codriver/`):

```
uv run acr-map-generator codriver-voice            # the English co-drivers; --list shows every voice in the bank
uv run --extra gui acr-map-generator tts-voice     # Linux: a British Piper voice (northern English male); --list shows the English ones
```

`build` only reruns what changed. Editing the line rebuilds the centre line and everything after it; while it
stays within 10 m of where the data was fetched, nothing is downloaded again.
Editing a road-surface stretch reruns the road surface and the exports.

To look at the result, the app's 3D view (Build) and Drive (Pacenotes) show the Stage IR as the game gets it:
the ground, the distant scenery, the aerial imagery on it, the centre line and gates, and the trees and buildings
as simple shapes at their measured height (a cone, a round crown, a box). To look at the meshes themselves,
the build can also make a stage package (optional: add `[export.package]` with an `id` to the stage file) that opens
in [Blender](https://www.blender.org/), with a drive-through camera (Space to play):

```
blender --python scripts/blender_view_package.py -- <project>/<stage>/build/package/<package id>
```

## Building into ACR

`builder/` builds a Stage IR into an ACR stage mod on your PC, using your own copy of the game. It is
[ACR Extra Stages](https://github.com/cherrymcgerry/acr-extrastages) by cherrymcgerry (MIT OR Apache-2.0),
included from my fork [icq4ever/acr-extrastages](https://github.com/icq4ever/acr-extrastages), which adds building
from a Stage IR without any DR2 data, menu registration from the IR, pacenotes and installing next to other stage
mods. Its licence files and notices are in `builder/`.

One-time setup (details in [builder/docs/ir-stages.md](builder/docs/ir-stages.md#one-time-setup)): the builder reuses
the game's files through hard links, so its work folder must be **on the game's drive**. Set `ACRXS_WORK` to a folder
there (in the app: Settings, Builder work folder), then build retoc, the mappings tool and the usmap for your game
build into it. The app's step 7 (Install) runs the commands below for you and lists what is still missing; by hand:

```powershell
$env:ACR_GAME_DIR = '<ACR dir>'
$env:ACRXS_WORK   = '<folder on the game drive>'
$env:ACR_USMAP    = "$env:ACRXS_WORK\mappings\<build>.usmap"
cd builder
pwsh -File scripts\gen-ir-spec.ps1 -Ir ..\out\<location>\stage_ir\<id> -Id <AcrId> -ContentRoot AcrMg   # spec from the IR
pwsh -File mods\additive\build.ps1 -Stages $env:ACRXS_WORK\acr\specs-ir -Prefix zz_acrmg -Verify      # build
pwsh -File scripts\install-ir-stages.ps1 -Prefix zz_acrmg                                             # install (game closed)
pwsh -File scripts\install-ir-stages.ps1 -Prefix zz_acrmg -Check                                      # still current?
```

Stages from this tool are packed as `zz_acrmg_*` under `/Game/AcrMg`. Menu name, location, country flag, surface,
length, logo and the route/elevation images come from the IR's `stage.json`. Install stacks ACRMG's menu tables on top of
every other installed stage mod (e.g. Sando, Thiérache); re-run it after adding, updating or removing another stage
mod, or after a game update.

- **Offline only.** Built stages are for offline, single-player play, not online or leaderboard modes.
- **Trademarked logos stay local.** Logos with event or federation marks go in the git-ignored `local/` folder,
  never in the repository ([docs/menu-images.md](docs/menu-images.md)).

More: [builder/docs/ir-stages.md](builder/docs/ir-stages.md) (setup, spec options, build, install),
[builder/docs/other-mods.md](builder/docs/other-mods.md) (living next to other stage mods),
[builder/docs/stage-ir.md](builder/docs/stage-ir.md#irs-from-other-producers-no-dr2-data) (IR contract, "IRs from
other producers") and [docs/stage-ir.md](docs/stage-ir.md#building-with-acr-extrastages).

## Where things are

Everything about a location is in its project folder ([docs/projects.md](docs/projects.md)), none of it versioned:

| Path | What | |
|---|---|---|
| `<location>.acrmg`, `<stage>/<stage>.route.geojson`, `<stage>/<stage>.toml` | **what you make**: the project file, each stage's route, its stage file, its pacenote edits | small; keep it, share it |
| `<stage>/stage_ir/<IR id>/` | **the results**: each stage's **Stage IR** for the builder (`stage.json`, `collision.glb`, `render/`) | about 60 MB a stage; the build makes it again |
| `<stage>/build/` | **the cache**: what the build downloads and computes on the way | hundreds of MB a stage; can be deleted, at the cost of downloading again |

In `<stage>/build/`:

| Path | What |
|---|---|
| `package/<id>/` | Stage package: tiled terrain glb, spline, metadata, menu images (optional, for the Blender viewer) |
| `centreline/centreline.geojson` | 3D road centre line: the stage's line as drawn; heights, width, crossfall and bridges from LiDAR; the LiDAR's own road-bed search as a suggestion |
| `terrain*/`, `roads/`, `route/` | Downloaded data and intermediate layers |
| `manifest.json` | Where every layer came from, licences, build state |

## Data sources and attribution

| Data | Source | Licence |
|---|---|---|
| Terrain (0.5–25 m) | IGN LiDAR HD (France incl. Corsica) | Etalab Licence Ouverte 2.0 |
| Terrain and vegetation height in Wales (1 m) | Welsh Government LiDAR 2020-2023 (DataMapWales) | Open Government Licence v3.0 |
| Terrain, vegetation height and road surface in Estonia (1 m) | Maa- ja Ruumiamet elevation models (DTM, nDSM) and classified LiDAR point cloud (the board's geoportal) | the board's open data licence (commercial use allowed, with the source and date) |
| Terrain in Catalonia (50 cm) | ICGC LiDAR terrain model 2021-2023 | CC BY 4.0 |
| Terrain elsewhere (30 m, a surface model) | Copernicus DEM GLO-30 (AWS) | Copernicus WorldDEM-30 licence (see [licensing](docs/licensing.md)) |
| Road surface area, side roads (~34 points/m²) | IGN LiDAR HD classified point clouds | Etalab Licence Ouverte 2.0 |
| Vegetation height (50 cm) | IGN LiDAR HD canopy height model (MNH) | Etalab Licence Ouverte 2.0 |
| Roads (route finding only) | OpenStreetMap via Overpass | ODbL |
| Ground colour (20 cm) | IGN BD ORTHO aerial imagery | Etalab Licence Ouverte 2.0 |
| Ground colour, map background (10–50 cm, Switzerland, Austria, Spain, Czechia, Estonia, USA, Japan, Québec) | The countries' own aerial imagery ([docs/data-sources.md](docs/data-sources.md#aerial-imagery)) | each its own (commercial use allowed, with attribution) |
| Ground colour, map background (10 m, elsewhere) | Copernicus Sentinel-2 satellite imagery (Earth Search on AWS) | Copernicus Sentinel data (commercial use allowed, with attribution) |

Credit the sources in anything made with this tool: **© IGN – LiDAR HD (Etalab 2.0)**,
**© IGN – BD ORTHO (Etalab 2.0)**, another country's imagery credit or **Contains modified Copernicus Sentinel data** (when the imagery step ran, whichever was used) and **© OpenStreetMap contributors (ODbL)**.
`manifest.json` lists the attribution for each stage.
Shipped road geometry is measured from LiDAR. OSM is used only to find the route.

**Please credit the tool too.** Exports carry a credit line ("Made with ACR Map Generator", shown in the ACR
location info box) next to the data attribution. When you publish a stage made with this tool, please keep it, or
mention ACR Map Generator with a link to this repository in your release notes. The code licence does not require
this; it is a request.

## Documentation

- [docs/architecture.md](docs/architecture.md): code layout, pipeline, adding data sources, stage files, conventions
- [docs/projects.md](docs/projects.md): projects, the projects folder, moving a project, 0.2.0 work moved in
- [docs/stage-format.md](docs/stage-format.md): the stage file (`acrmg/stage`), modelled on ACR's tables
- [docs/route-import.md](docs/route-import.md): a stage's route, timing and surfaces from a GPX / KML / KMZ / GeoJSON file
- [docs/how-it-works.md](docs/how-it-works.md): centreline, road width and profile, bridges, terrain mesh, vista
- [docs/stage-ir.md](docs/stage-ir.md): the Stage IR export and building it with acr-extrastages
- [docs/stage_package.md](docs/stage_package.md): stage package format
- [docs/data-sources.md](docs/data-sources.md): open LiDAR survey and data decisions
- [docs/roadmap.md](docs/roadmap.md): status and next steps
- [docs/menu-images.md](docs/menu-images.md): menu logo, tile and stage art (format, layout, rights)
- [docs/licensing.md](docs/licensing.md): licences of this repo, the source data and built stages
- [builder/docs/ir-stages.md](builder/docs/ir-stages.md), [builder/docs/other-mods.md](builder/docs/other-mods.md):
  building and installing IR stages with the builder
- [CONTRIBUTING.md](CONTRIBUTING.md): how to add stages, data sources and code
- [CHANGELOG.md](CHANGELOG.md), [SECURITY.md](SECURITY.md), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

## Disclaimer

- **Unofficial.** This is a fan-made tool. It is not affiliated with or endorsed by Kunos Simulazioni,
  Supernova Games, 505 Games, the FIA/WRC, or the organisers of any rally. Assetto Corsa Rally and all event
  names are trademarks of their respective owners. Stage files mention events only as factual references.
- **Not for real-world use.** Stages approximate real public roads from open data and may be inaccurate. Do not use
  them for navigation. These roads are open to traffic outside closed rally events, so respect local laws.
- **Game mods at your own risk.** Building and installing a stage uses your own copy of the game. Mods can stop
  working after game updates, and how they may be shared is governed by the game's terms. Back up before installing.
- **Offline, single-player.** Stages are meant for offline, single-player play. Stay out of online, leaderboard and
  competitive modes while modded stages are installed.
- **Be kind to data services.** IGN Géoplateforme and the Overpass API are free public services. The pipeline
  caches everything it downloads; avoid forced re-downloads and large batch runs.
- **No warranty.** The software is provided "as is" (see the licences).

## Support

Your support helps keep this project alive. Sponsorships are greatly appreciated.

- [GitHub Sponsors](https://github.com/sponsors/icq4ever)
- Kakao Pay: <br/>
<img src="assets/kakaoDonation.jpg" alt="Kakao Pay" width="300">

## Licence

- Code and docs: MIT OR Apache-2.0, at your option ([LICENSE-MIT](LICENSE-MIT), [LICENSE-APACHE](LICENSE-APACHE)).
- `builder/`: ACR Extra Stages (cherrymcgerry), MIT OR Apache-2.0, under its own licence files in `builder/`.
- Stage definitions (project files, stage files and routes, `examples/`): [CC BY-SA 4.0](locations/LICENSE).
- Stages built with this tool also carry their source data licences. See [docs/licensing.md](docs/licensing.md).
