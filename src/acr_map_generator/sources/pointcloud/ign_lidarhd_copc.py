"""IGN LiDAR HD classified point clouds (COPC.LAZ, 1 km tiles, ~34 points/m²) from the Géoplateforme.

A tile is ~175 MB, so only the chunks near the road are read: a COPC file keeps its points in an octree of
compressed chunks with an index, and the server answers HTTP Range requests. The tile list comes from the WFS layer
IGNF_LIDAR-HD_METADONNEE:metadata (`url_npl`). The server allows 1 request per second: requests are spaced
REQUEST_GAP s apart, neighbouring chunks are merged into one request, and every response is cached on disk.
Licence: Etalab Licence Ouverte 2.0 (attribution: IGN). Notes: devnote/research/2026-11-29-pointcloud.
"""

from __future__ import annotations

import hashlib
import json
import struct
import threading
import time
from dataclasses import dataclass
from pathlib import Path

import lazrs
import numpy as np
import requests
from pyproj import Transformer

from ...core.area import Area
from ...core.registry import USER_AGENT, SourceInfo, register
from ..terrain.ign_lidarhd import CRS, ENVELOPE

WFS_URL = "https://data.geopf.fr/wfs/ows"
TILE_LAYER = "IGNF_LIDAR-HD_METADONNEE:metadata"
REQUEST_GAP = 1.1  # s between requests (the server's limit is 1 per second)
MERGE_GAP = 256 * 1024  # bytes: chunks closer than this are fetched in one request
HEAD_BYTES = 65536  # header and VLRs (COPC info, LAZ VLR) fit in this

# LAS point format 6, 30 bytes
POINT_DTYPE = np.dtype(
    [
        ("X", "<i4"),
        ("Y", "<i4"),
        ("Z", "<i4"),
        ("intensity", "<u2"),
        ("returns", "u1"),  # return number (low 4 bits), number of returns (high 4 bits)
        ("flags", "u1"),
        ("classification", "u1"),
        ("user", "u1"),
        ("scan_angle", "<i2"),
        ("source", "<u2"),
        ("gps_time", "<f8"),
    ]
)
GROUND = 2

_lock = threading.Lock()
_last = [0.0]


@dataclass
class Points:
    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    intensity: np.ndarray
    classification: np.ndarray
    last_return: np.ndarray  # bool

    @staticmethod
    def concat(parts: list[Points]) -> Points:
        if not parts:
            e = np.empty(0)
            return Points(e, e, e, e.astype(np.uint16), e.astype(np.uint8), e.astype(bool))
        return Points(*(np.concatenate([getattr(p, f) for p in parts]) for f in Points.__dataclass_fields__))


def _get(url: str, cache: Path, rng: tuple[int, int] | None = None, params: dict | None = None) -> bytes:
    """GET (a byte range of) url, cached under cache/; never faster than one request per REQUEST_GAP s."""
    key = hashlib.sha1(repr((url, rng, sorted((params or {}).items()))).encode()).hexdigest()
    f = cache / f"{key}.bin"
    if f.exists():
        return f.read_bytes()
    headers = {"User-Agent": USER_AGENT}
    if rng:
        headers["Range"] = f"bytes={rng[0]}-{rng[1] - 1}"
    for attempt in range(4):
        with _lock:
            wait = REQUEST_GAP - (time.time() - _last[0])
            if wait > 0:
                time.sleep(wait)
            r = requests.get(url, params=params, headers=headers, timeout=120)
            _last[0] = time.time()
        if r.status_code in (200, 206):
            break
        time.sleep(5 * (attempt + 1))  # 429 or a server hiccup: back off
    else:
        raise RuntimeError(f"point cloud request failed ({r.status_code}): {url}")
    cache.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".part")
    tmp.write_bytes(r.content)
    tmp.replace(f)
    return r.content


class IgnLidarHDPointCloud:
    info = SourceInfo(
        id="ign_lidarhd_copc",
        kind="pointcloud",
        title="IGN LiDAR HD classified point cloud (COPC)",
        coverage="France incl. Corsica (progressive national coverage)",
        licence="Etalab Licence Ouverte 2.0",
        attribution="© IGN – LiDAR HD (Etalab 2.0)",
        url="https://geoservices.ign.fr/lidarhd",
        country="FR",
        envelope=ENVELOPE,
        crs=CRS,
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("the point cloud is read along the road only: process/pointcloud.py")

    def tiles(self, bbox: tuple[float, float, float, float], cache: Path) -> list[dict]:
        """The 1 km tiles over an EPSG:2154 bbox: [{"name", "url", "points", "acquired"}]."""
        inv = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)
        lon0, lat0 = inv.transform(bbox[0], bbox[1])
        lon1, lat1 = inv.transform(bbox[2], bbox[3])
        params = {
            "SERVICE": "WFS",
            "VERSION": "2.0.0",
            "REQUEST": "GetFeature",
            "TYPENAMES": TILE_LAYER,
            "OUTPUTFORMAT": "application/json",
            "BBOX": f"{lat0},{lon0},{lat1},{lon1},urn:ogc:def:crs:EPSG::4326",
        }
        feats = json.loads(_get(WFS_URL, cache, params=params))["features"]
        return [
            {
                "name": f["properties"]["coordonnees_nw"],
                "url": f["properties"]["url_npl"],
                "points": f["properties"].get("nombre_points"),
                "acquired": f["properties"].get("date_debut_acquisition"),
            }
            for f in feats
            if f["properties"].get("url_npl")
        ]

    def read_near(self, tile_url: str, pts: np.ndarray, band: float, cache: Path) -> tuple[Points, dict]:
        """The tile's points whose octree chunk lies within `band` m of any of the points (EPSG:2154, a line sampled
        every few metres), and what it cost."""
        head = _get(tile_url, cache, (0, HEAD_BYTES))
        hdr_size = struct.unpack_from("<H", head, 94)[0]
        n_vlr = struct.unpack_from("<I", head, 100)[0]
        fmt = head[104] & 0x3F
        if fmt != 6:
            raise ValueError(f"point format {fmt} (expected 6): {tile_url}")
        scale = np.array(struct.unpack_from("<3d", head, 131))
        offset = np.array(struct.unpack_from("<3d", head, 155))
        pos, laszip, copc = hdr_size, None, None
        for _ in range(n_vlr):
            user = head[pos + 2 : pos + 18].rstrip(b"\0").decode()
            rid, length = struct.unpack_from("<HH", head, pos + 18)
            body = head[pos + 54 : pos + 54 + length]
            if user == "laszip encoded" and rid == 22204:
                laszip = body
            elif user == "copc" and rid == 1:
                copc = struct.unpack_from("<5dQQ", body, 0)
            pos += 54 + length
        if laszip is None or copc is None:
            raise ValueError(f"not a COPC file: {tile_url}")
        cx, cy, _cz, half, _spacing, root_off, root_size = copc
        nodes, pages = [], [(root_off, root_size)]
        while pages:
            o, n = pages.pop()
            page = _get(tile_url, cache, (o, o + n))
            for i in range(n // 32):
                d, x, y, _z, no, size, count = struct.unpack_from("<4iQii", page, 32 * i)
                if count == -1:
                    pages.append((no, size))
                elif count > 0:
                    nodes.append((d, x, y, no, size, count))
        # chunks whose square comes within `band` of the points
        need = []
        for d, x, y, no, size, count in nodes:
            w = 2 * half / (1 << d)
            x0, y0 = cx - half + x * w, cy - half + y * w
            dx = np.maximum(np.maximum(x0 - pts[:, 0], pts[:, 0] - (x0 + w)), 0)
            dy = np.maximum(np.maximum(y0 - pts[:, 1], pts[:, 1] - (y0 + w)), 0)
            if (np.hypot(dx, dy) <= band).any():
                need.append((no, size, count))
        need.sort()
        merged: list[list[int]] = []
        for no, size, _count in need:
            if merged and no - merged[-1][1] <= MERGE_GAP:
                merged[-1][1] = max(merged[-1][1], no + size)
            else:
                merged.append([no, no + size])
        blobs = {(a, b): _get(tile_url, cache, (a, b)) for a, b in merged}
        parts = []
        for no, size, count in need:
            a, b = next(k for k in blobs if k[0] <= no and no + size <= k[1])
            out = bytearray(count * POINT_DTYPE.itemsize)
            lazrs.decompress_points_with_chunk_table(
                blobs[(a, b)][no - a : no - a + size], laszip, out, [(count, size)]
            )
            p = np.frombuffer(bytes(out), dtype=POINT_DTYPE)
            r = p["returns"]
            parts.append(
                Points(
                    p["X"] * scale[0] + offset[0],
                    p["Y"] * scale[1] + offset[1],
                    p["Z"] * scale[2] + offset[2],
                    p["intensity"].copy(),
                    p["classification"].copy(),
                    (r & 0x0F) == (r >> 4),
                )
            )
        cost = {"chunks": len(need), "requests": len(merged), "bytes": int(sum(b - a for a, b in merged))}
        return Points.concat(parts), cost


register(IgnLidarHDPointCloud())
