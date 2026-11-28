"""OSM road centrelines via the Overpass API, stored as GeoJSON in the working CRS.

Licence: ODbL (attribution: © OpenStreetMap contributors).
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import requests
from pyproj import Transformer

from ...core.area import Area
from ...core.registry import USER_AGENT, SourceInfo, register

# Public Overpass servers, tried in order: the next one when a server cannot be reached or stays busy.
# ACRMG_OVERPASS_URL (comma-separated) replaces the list, e.g. with your own server.
OVERPASS_URLS = [
    "https://overpass-api.de/api/interpreter",  # the main instance (FOSSGIS)
    "https://overpass.openstreetmap.fr/api/interpreter",  # OpenStreetMap France, whole planet
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]
CONNECT_TIMEOUT_S = 10
READ_TIMEOUT_S = 180

# Road classes that can plausibly host a rally stage. Paths and bridleways are included because rallies sometimes
# open one for the stage; the importer and the route step only use them where the drawn line / waypoints go.
HIGHWAYS = (
    "primary|secondary|tertiary|unclassified|residential|track|service|primary_link|secondary_link|tertiary_link"
    "|path|bridleway"
)
KEEP_TAGS = ("highway", "name", "ref", "surface", "tracktype", "lanes", "width", "oneway")


class Overpass:
    info = SourceInfo(
        id="overpass",
        kind="roads",
        title="OpenStreetMap roads (Overpass API)",
        coverage="Worldwide",
        licence="ODbL 1.0",
        attribution="© OpenStreetMap contributors (ODbL)",
        url="https://www.openstreetmap.org/copyright",
    )

    params = {"highways": HIGHWAYS}  # part of the roads step's fingerprint: changing it fetches again

    def covers(self, area: Area) -> bool:
        return True

    def fetch(self, area: Area, out_dir: Path) -> Path:
        out = out_dir / f"{self.info.id}.geojson"
        query = f"""
[out:json][timeout:120];
way["highway"~"^({HIGHWAYS})$"]({area.south},{area.west},{area.north},{area.east});
out geom tags;
"""
        elements = _query(query)

        t = Transformer.from_crs("EPSG:4326", area.crs, always_xy=True)
        features = []
        for el in elements:
            geom = el.get("geometry")
            if not geom or len(geom) < 2:
                continue
            coords = [list(t.transform(p["lon"], p["lat"])) for p in geom]
            tags = el.get("tags", {})
            props = {"osm_id": el["id"], **{k: tags[k] for k in KEEP_TAGS if k in tags}}
            features.append(
                {
                    "type": "Feature",
                    "properties": props,
                    "geometry": {"type": "LineString", "coordinates": coords},
                }
            )

        fc = {
            "type": "FeatureCollection",
            "crs": {"type": "name", "properties": {"name": area.crs}},
            "features": features,
        }
        out.write_text(json.dumps(fc), encoding="utf-8")
        print(f"{len(features)} roads")
        return out


RETRY_STATUS = {429, 502, 503, 504}  # busy / rate-limited: the public servers are often at capacity
RETRY_WAIT_S = (15, 30)  # per server, before moving on to the next


_last_good: str | None = None  # the server that answered last, tried first next time (this process)


def _servers() -> list[str]:
    env = os.environ.get("ACRMG_OVERPASS_URL", "").strip()
    urls = [u.strip() for u in env.split(",") if u.strip()] if env else list(OVERPASS_URLS)
    if _last_good in urls:
        urls.remove(_last_good)
        urls.insert(0, _last_good)
    return urls


def _query(query: str) -> list[dict]:
    """Run an Overpass query: each server in turn, waiting and retrying while one is busy."""
    errors = []
    for url in _servers():
        host = url.split("/")[2]
        for wait in (*RETRY_WAIT_S, None):
            try:
                r = requests.post(
                    url,
                    data={"data": query},
                    headers={"User-Agent": USER_AGENT},
                    timeout=(CONNECT_TIMEOUT_S, READ_TIMEOUT_S),
                )
            except requests.RequestException as e:
                errors.append(f"{host}: {type(e).__name__}")
                print(f"  Overpass {host} not reachable ({type(e).__name__}), trying the next server")
                break
            if r.status_code not in RETRY_STATUS:
                r.raise_for_status()
                global _last_good
                _last_good = url
                return r.json()["elements"]
            if wait is None:
                errors.append(f"{host}: busy ({r.status_code})")
                print(f"  Overpass {host} still busy ({r.status_code}), trying the next server")
                break
            print(f"  Overpass {host} busy ({r.status_code}), retrying in {wait} s")
            time.sleep(wait)
    raise RuntimeError("no Overpass server answered: " + "; ".join(errors))


register(Overpass())
