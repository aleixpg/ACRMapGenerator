"""Write docs/media/coverage.svg, the README's map of what data the app has where, from the providers themselves
(core/registry.py) and Natural Earth 1:10m (public domain, naturalearthdata.com; the files make_borders.py uses).

    uv run --with shapely python scripts/make_coverage_map.py [folder with the Natural Earth GeoJSON files]

Run it again after adding a provider for a country, or a better one.
"""

from __future__ import annotations

import sys
from html import escape
from pathlib import Path

import numpy as np
import shapely
from make_borders import COUNTRIES, LEAVE_OUT, ROOT, STATES, _read
from pyproj import Transformer
from shapely.geometry import box, shape
from shapely.ops import unary_union

from acr_map_generator.core import paths, registry

OUT = ROOT / "docs" / "media" / "coverage.svg"
FINE = 2.0  # m: terrain from the country's LiDAR, not a coarser model
# a provider that serves a part of its country without saying so in SourceInfo.region
PARTS = {"wales_lidar_dtm": "GB-WLS"}
# best first: (fill, what the legend says)
LEVELS = (
    ("#184f95", "LiDAR terrain, trees and buildings"),
    ("#5598e7", "The country's own terrain"),
    ("#b7d3f6", "The country's own aerial imagery"),
    ("#dcdbd6", "Everywhere else"),
)
NOTES = (
    "",
    "no trees or buildings from LiDAR",
    "terrain from the 30 m worldwide model",
    "works too: terrain 30 m, satellite imagery 10 m",
)
# the panels: CRS, what of the world is drawn (lon/lat), shown extent (lon/lat corners), place in the picture, the
# names on it
PANELS = (
    ("ESRI:54030", (-180, -57, 180, 84), (-180, -56, 180, 79), (0, 0, 960, 428), ("US", "CA-QC", "JP", "RE")),
    ("EPSG:3035", (-45, 20, 75, 80), (-10.5, 36.0, 28.5, 60.0), (0, 440, 560, 420), None),
)
EUROPE = (-11.0, 35.5, 32.0, 61.0)  # the second panel's place on the first
LABELS = {  # key: name, lon, lat (Europe and the insets)
    "FR": ("France", 2.4, 46.6), "ES-CT": ("Catalonia", 1.6, 41.75), "ES": ("Spain", -4.0, 39.6),
    "GB-WLS": ("Wales", -3.8, 52.3), "EE": ("Estonia", 25.8, 58.7), "PL": ("Poland*", 19.3, 52.1),
    "CZ": ("Czechia", 15.3, 49.75), "AT": ("Austria", 14.6, 47.45), "CH": ("Switzerland", 8.2, 46.8),
    "US": ("USA", -99, 39.5), "CA-QC": ("Québec", -73, 52.5), "JP": ("Japan", 139.0, 36.4),
    "RE": ("La Réunion", 55.53, -21.13),
}  # fmt: skip
OUTSIDE = {
    "GB-WLS": (-34, 0),
    "ES-CT": (38, 24),
    "CH": (-6, -24),
    "EE": (0, 30),
    "JP": (12, 34),
    "RE": (0, 26),
}  # px: names that do not fit, beside their place
DOTS = ("RE",)  # too small to see on the map: a dot


def _key(i: registry.SourceInfo) -> str:
    """The country or region a provider's data shows as: one of France's overseas departments by its own code."""
    return PARTS.get(i.id) or (i.region if "-" in i.region else i.country)


def levels(by_hand: bool = False) -> dict[str, int]:
    """{country or region: its place in LEVELS}, from what the providers there give; by_hand: with those too whose files
    the user downloads (SourceInfo.by_hand)."""
    kinds: dict[str, set[str]] = {}
    for p in registry.providers():
        i = p.info
        if not i.country or (i.by_hand and not by_hand):
            continue
        key = _key(i)
        fine = i.kind != "terrain" or i.res <= FINE
        kinds.setdefault(key, set()).add(i.kind if fine else "coarse terrain")
    out = {}
    for key, k in kinds.items():
        k = k | kinds.get(key.split("-")[0], set())  # a region has its country's too
        if {"terrain", "pointcloud"} <= k:
            out[key] = 0
        elif k & {"terrain", "coarse terrain"}:
            out[key] = 1
        elif "imagery" in k:
            out[key] = 2
    return out


def _path(geom) -> str:
    parts = []
    for poly in getattr(geom, "geoms", [geom]):
        if poly.geom_type != "Polygon" or poly.is_empty:
            continue
        for ring in (poly.exterior, *poly.interiors):
            pts = np.round(np.asarray(ring.coords)[:-1], 1)
            pts = pts[np.r_[True, (np.diff(pts, axis=0) != 0).any(axis=1)]]
            if len(pts) > 2:
                parts.append("M" + "L".join(f"{x:g} {y:g}" for x, y in pts) + "Z")
    return "".join(parts)


def main() -> None:
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else paths.cache_dir() / "natural_earth"
    lands: dict[str, list] = {}
    for f in _read(folder, COUNTRIES):
        lands.setdefault(f["properties"]["ISO_A2_EH"], []).append(shape(f["geometry"]))
    regions: dict[str, list] = {}
    for f in _read(folder, STATES):
        p, g = f["properties"], f["geometry"]
        if g is None:
            continue
        for key in {p["iso_3166_2"], (p.get("region_cod") or "").replace(".", "-")}:
            regions.setdefault(key, []).append(g)
        if p.get("geonunit") == "Wales":
            regions.setdefault("GB-WLS", []).append(g)
    level, better = levels(), {k for k, v in levels(by_hand=True).items() if v < levels().get(k, 3)}
    shapes = {k: unary_union(v) for k, v in lands.items()}
    ours = {_key(p.info): p.info.envelope for p in registry.providers() if p.info.envelope}
    # Natural Earth has an overseas department in its country's shape: cut out as its own
    for i in (p.info for p in registry.providers()):
        if i.region and "-" not in i.region and _key(i) not in shapes:
            shapes[_key(i)] = shapes[i.region].intersection(box(*i.envelope))
            shapes[i.region] = shapes[i.region].difference(box(*i.envelope))
    for key in level:
        if "-" in key:
            shapes[key] = unary_union([shape(g) for g in regions[key]])
        elif key in ours:  # without what no provider there serves: far islands, Alaska
            served = shapes[key].intersection(box(*ours[key]))
            for part in LEAVE_OUT.get(key, ()):
                served = served.difference(unary_union([shape(g) for g in regions[part]]).buffer(0.01))
            shapes[key + " (rest)"], shapes[key] = shapes[key].difference(served), served

    body = [
        '<pattern id="hand" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        f'<rect width="2.6" height="7" fill="{LEVELS[0][0]}"/></pattern>'
    ]
    for n, (crs, world, (w, s, e, north), (px, py, pw, ph), named) in enumerate(PANELS):
        t = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        x0, y0, x1, y1 = t.transform_bounds(w, s, e, north)
        k = min(pw / (x1 - x0), ph / (y1 - y0))  # the whole extent in the panel
        cx, cy = (x0 + x1) / 2, (y0 + y1) / 2

        def place(x, y, t=t, k=k, cx=cx, cy=cy, at=(px + pw / 2, py + ph / 2)):
            x, y = t.transform(x, y)
            return at[0] + (np.asarray(x) - cx) * k, at[1] - (np.asarray(y) - cy) * k

        frame = box(px, py, px + pw, py + ph)
        body.append(f'<rect x="{px}" y="{py}" width="{pw}" height="{ph}" rx="8" fill="#eef1f4"/>')
        body.append(f'<clipPath id="p{n}"><rect x="{px}" y="{py}" width="{pw}" height="{ph}" rx="8"/></clipPath>')
        body.append(f'<g clip-path="url(#p{n})" stroke="#fcfcfb" stroke-width="0.8" stroke-linejoin="round">')
        for key, g in sorted(
            shapes.items(), key=lambda kv: ("-" in kv[0] and kv[0] != "-99", level.get(kv[0], 3) != 3)
        ):
            g = g.intersection(box(world[0], world[1], world[2], world[3]))
            if g.is_empty:
                continue
            g = (
                shapely.transform(g.segmentize(1.0), place, interleaved=False)
                .buffer(0)
                .simplify(0.5)
                .intersection(frame.buffer(3))
            )
            if d := _path(g):
                body.append(f'<path fill="{LEVELS[level.get(key, 3)][0]}" d="{d}"/>')
                if key in better:
                    body.append(f'<path fill="url(#hand)" d="{d}"/>')
        body.append("</g>")
        for key, (name, lon, lat) in LABELS.items():
            x, y = place(lon, lat)
            if key not in level or (key not in named if named else key in PANELS[0][4]):
                continue
            dx, dy = OUTSIDE.get(key, (0, 0))
            light = level[key] == 0 and not (dx or dy)
            if key in DOTS:
                body.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3.5" fill="{LEVELS[level[key]][0]}"/>')
            halo = "" if light else ' stroke="#fcfcfb" stroke-width="3" paint-order="stroke" stroke-linejoin="round"'
            if dx or dy:
                body.append(
                    f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x + dx:.1f}" y2="{y + dy:.1f}" stroke="#52514e" stroke-width="1"/>'
                )
            body.append(
                f'<text x="{x + dx:.1f}" y="{y + dy + 4:.1f}" text-anchor="middle" font-size="13" font-weight="600" '
                f'fill="{"#ffffff" if light else "#0b0b0b"}"{halo}>{escape(name)}</text>'
            )
        if n == 0:
            xs, ys = place(*np.array([(EUROPE[a], EUROPE[b]) for a, b in ((0, 1), (2, 1), (2, 3), (0, 3))]).T)
            x, y = min(xs), min(ys)
            body.append(
                f'<rect x="{x:.0f}" y="{y:.0f}" width="{max(xs) - x:.0f}" height="{max(ys) - y:.0f}" rx="3" fill="none" '
                'stroke="#0b0b0b" stroke-width="1.2"/>'
            )
    legend = []
    for k, (fill, text) in enumerate(LEVELS):
        y = 474 + k * 62
        legend.append(f'<rect x="592" y="{y}" width="22" height="22" rx="4" fill="{fill}"/>')
        legend.append(
            f'<text x="626" y="{y + (11 if NOTES[k] else 16)}" font-size="14" font-weight="600" fill="#0b0b0b">{escape(text)}</text>'
        )
        if NOTES[k]:
            legend.append(f'<text x="626" y="{y + 27}" font-size="12" fill="#52514e">{escape(NOTES[k])}</text>')
    if better:
        y = 474 + 4 * 62
        legend.append(f'<rect x="592" y="{y}" width="22" height="22" rx="4" fill="{LEVELS[1][0]}"/>')
        legend.append(f'<rect x="592" y="{y}" width="22" height="22" rx="4" fill="url(#hand)"/>')
        legend.append(
            f'<text x="626" y="{y + 11}" font-size="14" font-weight="600" fill="#0b0b0b">Files you download by hand</text>'
        )
        legend.append(
            f'<text x="626" y="{y + 27}" font-size="12" fill="#52514e">'
            "with them: LiDAR terrain, trees and buildings</text>"
        )
    if any(p.info.hosts for p in registry.providers()):
        legend.append(
            '<text x="592" y="808" font-size="12" fill="#52514e">* only where its servers answer (it seems, from the EU)</text>'
        )
    said = "; ".join(
        f"{text}: {', '.join(LABELS[k][0].rstrip('*') for k in LABELS if level.get(k) == n)}"
        for n, (_, text) in enumerate(LEVELS[:3])
    )
    OUT.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-12 -12 984 884" role="img" '
        "font-family=\"system-ui,-apple-system,'Segoe UI',Helvetica,Arial,sans-serif\">"
        f"<title>Where ACR Map Generator has detailed data</title><desc>{escape(said)}.</desc>"
        '<rect x="-12" y="-12" width="984" height="884" rx="14" fill="#fcfcfb"/>' + "".join(body + legend) + "</svg>\n",
        encoding="utf-8",
        newline="\n",
    )
    print(f"{OUT.relative_to(ROOT)}: {OUT.stat().st_size / 1024:.0f} KB\n{said}")


if __name__ == "__main__":
    main()
