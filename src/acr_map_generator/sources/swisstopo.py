"""swisstopo (Switzerland): the files of its elevation products over an area, from its STAC API (no account, no key).

Each product is a collection of 1 x 1 km tiles in LV95 (EPSG:2056, heights LN02), an item per tile and year, e.g.
`swissalti3d_2024_2574-1097` (E 2574-2575 km, N 1097-1098 km). The newest year of a tile is used:
- swissALTI3D, the terrain, 0.5 m and 2 m (COG): sources/terrain/switzerland_swisstopo.py;
- swissSURFACE3D Raster, the surface (tree tops, roofs), 0.5 m (COG): sources/canopy/switzerland_swisstopo.py;
- swissSURFACE3D, the classified point cloud: sources/pointcloud/switzerland_swisstopo.py.

Terms: swisstopo's free geodata, commercial use allowed, the source named
(https://www.swisstopo.admin.ch/en/terms-of-use-free-geodata-and-geoservices). Fair use of the servers: an app's
requests are fine, no bulk harvesting (https://www.geo.admin.ch/en/general-terms-of-use-fsdi).
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

import requests
from pyproj import Transformer

from ..core import borders
from ..core.registry import USER_AGENT

CRS = "EPSG:2056"  # CH1903+ / LV95, the tiles' CRS
LICENCE = "swisstopo free geodata (OGD), commercial use allowed with the source named"
ATTRIBUTION = "© swisstopo"
TERMS = "https://www.swisstopo.admin.ch/en/terms-of-use-free-geodata-and-geoservices"  # linked from a stage's credits
ENVELOPE = borders.bounds("CH")
STAC = "https://data.geo.admin.ch/api/stac/v1/collections/{collection}/items"
TERRAIN = "ch.swisstopo.swissalti3d"
SURFACE = "ch.swisstopo.swisssurface3d-raster"
POINTS = "ch.swisstopo.swisssurface3d"
TILE = 1000.0  # m
SQUARE = 5  # km: the tiles are listed a square of this side at a time
PAGE = 100  # items in an answer
KEPT_DAYS = 30  # a listing kept on disk is asked for again after that: for tiles published since
_known: dict[tuple[str, int, int], list[dict]] = {}
_lock = threading.Lock()


def _get(url: str, params: dict | None) -> dict:
    for attempt in range(3):
        try:
            r = requests.get(url, params=params, headers={"User-Agent": USER_AGENT}, timeout=60)
            if r.status_code < 500 and r.status_code != 429:
                r.raise_for_status()
                return r.json()
            r.raise_for_status()
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as e:
            status = e.response.status_code if e.response is not None else None
            if attempt == 2 or (status is not None and status < 500 and status != 429):
                raise
        time.sleep(3 * (attempt + 1))
    raise AssertionError("unreachable")


def newest(features: list[dict]) -> list[dict]:
    """The newest item of each tile among a STAC answer's features: [{"tile": (E km, N km), "year", "urls"}]."""
    found: dict[tuple[int, int], dict] = {}
    for f in features:
        m = re.fullmatch(r"[a-z0-9-]+_(\d{4})_(\d{4})-(\d{4})", f["id"])
        if not m:
            continue
        year, tile = int(m.group(1)), (int(m.group(2)), int(m.group(3)))
        if tile not in found or year > found[tile]["year"]:
            urls = sorted(a["href"] for a in f.get("assets", {}).values())
            found[tile] = {"tile": tile, "year": year, "urls": urls}
    return [found[t] for t in sorted(found)]


def _listed(collection: str, i: int, j: int) -> list[dict]:
    """The newest tiles of a square of SQUARE km, asked for once in a run."""
    key = (collection, i, j)
    with _lock:
        if key in _known:
            return _known[key]
    inv = Transformer.from_crs(CRS, "EPSG:4326", always_xy=True)
    x0, y0, side = i * SQUARE * TILE, j * SQUARE * TILE, SQUARE * TILE
    w, s, e, n = inv.transform_bounds(x0, y0, x0 + side, y0 + side)
    url: str | None = STAC.format(collection=collection)
    params: dict | None = {"bbox": f"{w:.6f},{s:.6f},{e:.6f},{n:.6f}", "limit": PAGE}
    features: list[dict] = []
    while url:
        page = _get(url, params)
        features += page["features"]
        url = next((ln["href"] for ln in page.get("links", []) if ln.get("rel") == "next"), None)
        params = None  # the next page's address has them
    # the answer has the neighbours the box touches too: they belong to other squares
    out = [t for t in newest(features) if (t["tile"][0] // SQUARE, t["tile"][1] // SQUARE) == (i, j)]
    with _lock:
        _known[key] = out
    return out


def _square(collection: str, i: int, j: int, cache: Path | None) -> list[dict]:
    """The tiles of a square: the newest, or under `cache` those its files were chosen from. A kept listing is asked for
    again after KEPT_DAYS, or while it is empty, and only gains tiles: one it has stays at its year, whose file (up to
    630 MB) is there already. Without an answer the kept one serves."""
    if cache is None:
        return _listed(collection, i, j)
    kept = cache / "swisstopo" / f"{collection.rpartition('.')[2]}_{i * SQUARE}_{j * SQUARE}.json"
    had: list[dict] = []
    if kept.exists():
        had = [{**t, "tile": tuple(t["tile"])} for t in json.loads(kept.read_text(encoding="utf-8"))]
        if had and time.time() - kept.stat().st_mtime < KEPT_DAYS * 86400:
            return had
    try:
        now = _listed(collection, i, j)
    except requests.RequestException:
        if had:
            return had
        raise
    by = {t["tile"]: t for t in (*now, *had)}
    out = [by[t] for t in sorted(by)]
    kept.parent.mkdir(parents=True, exist_ok=True)
    tmp = kept.with_suffix(".part")
    tmp.write_text(json.dumps(out), encoding="utf-8")
    tmp.replace(kept)
    return out


def tiles(
    collection: str, bbox: tuple[float, float, float, float], ending: str, cache: Path | None = None
) -> list[tuple[tuple[int, int], str]]:
    """The newest tiles over an LV95 bbox with a file whose name ends in `ending` (a regular expression): [((E km,
    N km), url)]."""
    e0, n0, e1, n1 = (int(v // TILE) for v in bbox)
    out = []
    for i in range(e0 // SQUARE, e1 // SQUARE + 1):
        for j in range(n0 // SQUARE, n1 // SQUARE + 1):
            for t in _square(collection, i, j, cache):
                e, n = t["tile"]
                if not (e0 <= e <= e1 and n0 <= n <= n1):
                    continue
                url = next((u for u in t["urls"] if re.search(f"(?:{ending})$", u)), None)
                if url:
                    out.append((t["tile"], url))
    return out


def rasters(collection: str, bbox: tuple[float, float, float, float], res: float, crs: str) -> list[str]:
    """The GeoTIFFs of a product over a bbox in `crs`, for a grid at res m."""
    if crs != CRS:
        bbox = Transformer.from_crs(crs, CRS, always_xy=True).transform_bounds(*bbox)
    found = []
    if res >= 2:
        found = tiles(collection, bbox, r"_2_2056_5728\.tif")  # only the terrain has one at 2 m
    return [u for _, u in found or tiles(collection, bbox, r"_0\.5_2056_5728\.tif")]
