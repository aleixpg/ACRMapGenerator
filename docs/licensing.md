# Licences and attribution

What applies to this repository and to stages built with it. This is a summary, not legal advice.

## This repository

| Part | Licence |
|---|---|
| Code (`src/`, `scripts/`, `tests/`) | MIT OR Apache-2.0, at your option ([LICENSE-MIT](../LICENSE-MIT), [LICENSE-APACHE](../LICENSE-APACHE)) |
| Stage definitions (`stages/*.toml`) | CC BY-SA 4.0 ([stages/LICENSE](../stages/LICENSE)) |
| Example route files (`examples/`) | ODbL 1.0: they follow OpenStreetMap roads ("© OpenStreetMap contributors") |

A route file saved from the GUI with a stage drawn there (or a line extended along the roads) holds OpenStreetMap
road geometry, so it is ODbL data too: share it under ODbL with "© OpenStreetMap contributors". A drawn stage's
folder says so in its description. A line you draw by hand (e.g. in Google Earth) is your own.
| Documentation (`docs/`, README) | MIT OR Apache-2.0, like the code |

The licence of a program does not cover what it produces. Stages built with this tool carry the obligations of
their **source data** and of the **stage definition** they were built from.

## Source data

| Source | Licence | Obligation |
|---|---|---|
| IGN LiDAR HD (terrain) | Etalab Licence Ouverte 2.0 | attribute "© IGN – LiDAR HD (Etalab 2.0)"; commercial use allowed |
| IGN BD ORTHO (ground colour) | Etalab Licence Ouverte 2.0 | attribute "© IGN – BD ORTHO (Etalab 2.0)"; commercial use allowed |
| OpenStreetMap (route finding only) | ODbL 1.0 | attribute "© OpenStreetMap contributors"; OSM-derived *data* must stay ODbL |

OSM is used only to locate the route; shipped geometry is measured from LiDAR, and layers derived from OSM are
flagged `osm_derived` in the manifest and never exported. A stage file holds a few OSM-derived points: the
waypoints (OSM road nodes) and, when the route file has no surface placemarks, the points where the surface
changes (from OSM `surface` / `highway` tags). These are a handful of facts per stage, which we treat as an
insubstantial extract under ODbL, not an OSM database (see the OSM Foundation's
[Substantial guideline](https://osmfoundation.org/wiki/Licence/Community_Guidelines/Substantial_-_Guideline):
fewer than 100 features, not extracted systematically). So a built stage is a produced work that needs the OSM
attribution but does not have to be released under ODbL. `data/<stage>/manifest.json` lists the attribution per
stage.

## Crediting the tool

Exports carry a tool credit next to the data attribution: `sources.credit` / `sources.url` in the Stage IR
(appended to the ACR location info box by the builder) and `producer.credit` / `producer.url` in the package. The
code licence does not cover output, so this is a request, not an obligation: please keep the credit, or name
ACR Map Generator with a link to the repository when you publish a stage made with it.

## Stage definitions (CC BY-SA 4.0)

A stage file is a small dataset (route, surfaces, notes). If you publish a stage built from it, credit the stage
file and its contributors. If you publish a modified stage file, share it under CC BY-SA 4.0.

## Built mods

Building a Stage IR into Assetto Corsa Rally (acr-extrastages) uses assets from your own copy of the game.
Whether and how such mods may be distributed is governed by the game's terms, not by this repository.

## Names

`[stage] name` (the menu name) uses place names only. Event names such as "Tour de Corse", "WRC" or "Rallye de France" are
trademarks. Stage files may mention them as factual references (e.g. which event used a road), but not as product names.
