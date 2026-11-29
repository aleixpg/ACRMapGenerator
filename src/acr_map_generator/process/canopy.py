"""Canopy height along the route: tiles of the canopy height model (vegetation height above the ground) within
BUFFER m of the OSM route guide. The centre line search uses it to tell road under trees (where the terrain model
is interpolated from few ground points) from open road."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ..core import manifest, registry
from ..core.stage import Stage
from .corridor import route_tiles

RES = 1.0  # m (the model is 0.5 m; 1 m is enough to tell trees over the road)
TILE = 256.0  # m
BUFFER = 25.0  # m either side of the route guide (the centre line search looks up to 12 m away)
OVERLAP = 2.0  # m


def fetch_canopy(stage: Stage) -> Path:
    area = stage.area
    guide = manifest.layer_path(area, "route")
    if guide is None:
        raise FileNotFoundError(f"needs the route guide first; run: build {stage.name}")
    line = np.array(json.loads(guide.read_text(encoding="utf-8"))["features"][0]["geometry"]["coordinates"])[:, :2]
    provider = registry.select("canopy", area)
    keys = route_tiles(line, BUFFER, TILE)
    out_dir = area.kind_dir("canopy")
    tiles = []
    print(f"  canopy: {len(keys)} tiles of {TILE:.0f} m at {RES} m")
    for n, (ix, iy) in enumerate(keys, 1):
        f = out_dir / f"tile_{ix}_{iy}.tif"
        if not f.exists():
            bbox = (ix * TILE - OVERLAP, iy * TILE - OVERLAP, (ix + 1) * TILE + OVERLAP, (iy + 1) * TILE + OVERLAP)
            provider.fetch_bbox(bbox, RES, f)
        tiles.append({"file": f.name, "ix": ix, "iy": iy})
        if n % 10 == 0 or n == len(keys):
            print(f"  {n}/{len(keys)}")
    index = out_dir / "index.json"
    index.write_text(
        json.dumps({"res": RES, "tile_m": TILE, "buffer_m": BUFFER, "tiles": tiles}, indent=1), encoding="utf-8"
    )
    manifest.record(area, provider, index, extra={"resolution_m": RES, "tiles": len(tiles)})
    return index
