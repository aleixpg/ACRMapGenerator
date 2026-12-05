# Corsica: Tour de Corse 1998 SS8, Muracciole – Noceta

| File | |
|---|---|
| [`corsica.acrmg`](corsica.acrmg) | the project file: the location `corsica`, "Corsica", FR |
| [`ss8/ss8.route.geojson`](ss8/ss8.route.geojson) | its route file: the line |
| [`ss8/ss8.toml`](ss8/ss8.toml) | the stage `corsica_ss8`: Muracciole → Vezzani → Rospigliani → Noceta (D 343, D 243, D 43), 16.3 km timed, tarmac |

The first stage built with ACR Map Generator and driven start to finish in the game (2026-11-15). Its line
(`ss8/ss8.route.geojson`) is its 0.3.0 build's centre line; it has no start, stop or surface placemarks (the start
goes to the first straight, level spot). Its Stage IR id is `corsica_muracciole_noceta`.

To use it, copy this folder into your projects folder ([examples/README.md](../README.md#using-one)), then
open `corsica.acrmg` in the app or `uv run acr-map-generator build corsica_ss8`.

## Licence

The stage file is CC BY-SA 4.0, as all stage definitions ([locations/LICENSE](../../locations/LICENSE)). Its line
follows OpenStreetMap roads (© OpenStreetMap contributors, ODbL) as refined on IGN LiDAR; the built stage carries IGN data (Etalab 2.0).
