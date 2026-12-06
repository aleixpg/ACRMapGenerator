"""Finding a place for the map: a position typed in ("58.03, 26.48"), else a name looked up in OpenStreetMap's
Nominatim (https://nominatim.org).

Nominatim's usage policy (https://operations.osmfoundation.org/policies/nominatim/): at most one request a second,
an identifying User-Agent, no search while typing (the app asks on Enter only), results cached. Its data is OSM's
(ODbL): the map credits OpenStreetMap already.
"""

from __future__ import annotations

import re
import threading
import time

import requests

from ..core.registry import USER_AGENT

SEARCH_URL = "https://nominatim.openstreetmap.org/search"
AGENT = f"{USER_AGENT} (+https://github.com/icq4ever/ACRMapGenerator)"
MIN_INTERVAL_S = 1.0  # the policy's limit
LIMIT = 8

_lock = threading.Lock()
_last = 0.0
_cache: dict[str, list[dict]] = {}

_NUM = r"[-+]?\d+(?:\.\d+)?"
_PAIR = re.compile(rf"^\s*({_NUM})\s*[,;\s]\s*({_NUM})\s*$")


def position(text: str) -> dict | None:
    """A position typed in: "lat, lon" (as Google Maps copies it), or "lon, lat" when the first cannot be a
    latitude. None when the text is not two numbers."""
    m = _PAIR.match(text.replace("°", " "))
    if not m:
        return None
    a, b = float(m.group(1)), float(m.group(2))
    if abs(a) <= 90 and abs(b) <= 180:
        lat, lon = a, b
    elif abs(b) <= 90 and abs(a) <= 180:
        lat, lon = b, a
    else:
        return None
    return {"name": f"{lat:.5f}, {lon:.5f}", "lat": lat, "lon": lon, "bbox": None, "kind": "position"}


def search(text: str) -> list[dict]:
    """Places for `text`: [{name, lat, lon, bbox: [south, west, north, east] or None, kind}], best first."""
    text = " ".join(text.split())
    if not text:
        return []
    pos = position(text)
    if pos:
        return [pos]
    key = text.casefold()
    if key in _cache:
        return _cache[key]
    global _last
    with _lock:  # one request at a time, a second apart
        wait = _last + MIN_INTERVAL_S - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        try:
            r = requests.get(
                SEARCH_URL,
                params={"q": text, "format": "jsonv2", "limit": LIMIT},
                headers={"User-Agent": AGENT},
                timeout=20,
            )
        finally:
            _last = time.monotonic()
    r.raise_for_status()
    out = []
    for p in r.json():
        bb = p.get("boundingbox")
        out.append(
            {
                "name": p.get("display_name") or text,
                "lat": float(p["lat"]),
                "lon": float(p["lon"]),
                "bbox": [float(bb[0]), float(bb[2]), float(bb[1]), float(bb[3])] if bb and len(bb) == 4 else None,
                "kind": p.get("type") or p.get("category") or "",
            }
        )
    _cache[key] = out
    return out
