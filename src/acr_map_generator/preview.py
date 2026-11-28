"""Render a hillshade of the DTM with OSM roads on top, to eyeball data quality and alignment."""

from __future__ import annotations

import json
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import rasterio  # noqa: E402
from pyproj import Transformer  # noqa: E402

from .core import manifest  # noqa: E402
from .core.area import Area  # noqa: E402

ROAD_COLORS = {
    "primary": "#d62728",
    "secondary": "#ff7f0e",
    "tertiary": "#e6c229",
    "unclassified": "#1f77b4",
    "track": "#8c564b",
}

MARK_COLORS = {"start": "#2e7dff", "finish": "#2e7dff", "stop": "#2e7dff", "split": "#e53935", "surface": "#ffb000"}


def hillshade(z: np.ndarray, res: float, azimuth: float = 315.0, altitude: float = 45.0) -> np.ndarray:
    dy, dx = np.gradient(z, res)
    slope = np.arctan(np.hypot(dx, dy))
    aspect = np.arctan2(-dx, dy)
    az, alt = np.radians(azimuth), np.radians(altitude)
    hs = np.sin(alt) * np.cos(slope) + np.cos(alt) * np.sin(slope) * np.cos(az - aspect)
    return np.clip(hs, 0, 1)


def render_preview(
    area: Area,
    out: Path | None = None,
    max_px: int = 4000,
    waypoints: list[tuple[float, float]] | None = None,  # WGS84 (lon, lat), drawn as numbered markers
) -> Path:
    out = out or area.data_dir / "preview.png"
    dtm_path = manifest.layer_path(area, "terrain")
    if dtm_path is None:
        raise FileNotFoundError(f"no terrain layer for {area.name!r}; run: build {area.name}")
    with rasterio.open(dtm_path) as src:
        step = max(1, int(np.ceil(max(src.width, src.height) / max_px)))
        z = src.read(1)[::step, ::step].astype(np.float64)
        nodata = src.nodata
        b = src.bounds
        res = src.res[0] * step
    mask = z == nodata
    z[mask] = np.nan
    fill = np.nanmean(z)
    hs = hillshade(np.where(mask, fill, z), res)
    hs[mask] = np.nan

    extent = (b.left, b.right, b.bottom, b.top)
    h, w = hs.shape
    fig, ax = plt.subplots(figsize=(w / 200, h / 200), dpi=200)
    ax.imshow(hs, cmap="gray", extent=extent, interpolation="bilinear")

    roads_path = manifest.layer_path(area, "roads")
    if roads_path is not None:
        for f in json.loads(roads_path.read_text(encoding="utf-8"))["features"]:
            hw = f["properties"].get("highway", "")
            color = ROAD_COLORS.get(hw.removesuffix("_link"), "#2ca02c")
            xy = np.array(f["geometry"]["coordinates"])
            ax.plot(xy[:, 0], xy[:, 1], color=color, linewidth=0.6, alpha=0.8)

    for kind, color, lw in (("route", "#1f77b4", 0.8), ("centreline", "#ff00ff", 0.8)):
        lp = manifest.layer_path(area, kind)
        if lp is not None:
            xy = np.array(json.loads(lp.read_text(encoding="utf-8"))["features"][0]["geometry"]["coordinates"])
            ax.plot(xy[:, 0], xy[:, 1], color=color, linewidth=lw, alpha=0.9)

    if waypoints:
        t = Transformer.from_crs("EPSG:4326", area.crs, always_xy=True)
        for k, (lon, lat) in enumerate(waypoints):
            x, y = t.transform(lon, lat)
            ax.plot(x, y, "o", ms=6, mfc="white", mec="black", mew=0.8)
            ax.annotate(str(k), (x, y), fontsize=4, ha="center", va="center")

    ax.set_xlim(extent[0], extent[1])
    ax.set_ylim(extent[2], extent[3])
    ax.set_axis_off()
    ax.text(
        0.005,
        0.005,
        " · ".join(manifest.attributions(area)),
        transform=ax.transAxes,
        fontsize=5,
        color="black",
        ha="left",
        va="bottom",
        bbox={"facecolor": "white", "alpha": 0.7, "edgecolor": "none", "pad": 1.5},
    )
    fig.subplots_adjust(0, 0, 1, 1)
    fig.savefig(out, dpi=200)
    plt.close(fig)
    print(f"wrote {out}")
    return out


def render_import(
    features: list[dict],
    trace_xy: np.ndarray,
    route_xy: np.ndarray,
    waypoints_xy: list[tuple[float, float]],
    out: Path,
    title: str = "",
    margin: float = 300.0,
    marks: list[dict] | None = None,  # {name, xy, kind}: timing points and surface changes on the route
) -> Path:
    """import-route check plot (no terrain needed): OSM roads, the trace, the matched route, the waypoints and the
    placemarks (timing points blue / splits red / surface changes amber)."""
    x0, y0 = np.minimum(trace_xy.min(axis=0), route_xy.min(axis=0)) - margin
    x1, y1 = np.maximum(trace_xy.max(axis=0), route_xy.max(axis=0)) + margin
    w, h = x1 - x0, y1 - y0
    scale = 12.0 / max(w, h)
    fig, ax = plt.subplots(figsize=(max(4.0, w * scale), max(4.0, h * scale)), dpi=150)
    for f in features:
        xy = np.array(f["geometry"]["coordinates"])
        if xy[:, 0].max() < x0 or xy[:, 0].min() > x1 or xy[:, 1].max() < y0 or xy[:, 1].min() > y1:
            continue
        has_ref = bool(f["properties"].get("ref"))
        ax.plot(xy[:, 0], xy[:, 1], color="#888888", linewidth=0.9 if has_ref else 0.5, alpha=0.7, zorder=1)
    ax.plot(route_xy[:, 0], route_xy[:, 1], color="#1f77b4", linewidth=3.0, alpha=0.6, zorder=2, label="route (OSM)")
    ax.plot(trace_xy[:, 0], trace_xy[:, 1], color="#d62728", linewidth=1.0, linestyle="--", zorder=3, label="trace")
    for k, (x, y) in enumerate(waypoints_xy):
        c = "#2ca02c" if k == 0 else "#000000" if k == len(waypoints_xy) - 1 else "#ff7f0e"
        ax.plot(x, y, "o", color=c, markersize=7, markeredgecolor="white", zorder=4)
        ax.annotate(str(k + 1), (x, y), xytext=(5, 5), textcoords="offset points", fontsize=9, weight="bold", zorder=5)
    for m in marks or []:
        c = MARK_COLORS.get(m["kind"], "#ffb000")
        ax.plot(*m["xy"], "D", color=c, markersize=6, markeredgecolor="white", zorder=6)
        ax.annotate(m["name"], m["xy"], xytext=(6, -10), textcoords="offset points", fontsize=7, color=c, zorder=7)
    # 1 km scale bar
    sx, sy = x0 + 0.05 * w, y0 + 0.05 * h
    ax.plot([sx, sx + 1000], [sy, sy], color="black", linewidth=2)
    ax.annotate("1 km", (sx + 500, sy), xytext=(0, 4), textcoords="offset points", ha="center", fontsize=8)
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    ax.legend(loc="upper right", fontsize=8)
    if title:
        ax.set_title(title, fontsize=10)
    fig.tight_layout()
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out)
    plt.close(fig)
    return out


LEAFLET = "https://unpkg.com/leaflet@1.9.4/dist"


def render_import_html(
    trace_ll: list[tuple[float, float]],
    route_ll: list[tuple[float, float]],
    waypoints: list[dict],
    out: Path,
    title: str = "",
    marks: list[dict] | None = None,  # {name, lat, lon, kind}
) -> Path:
    """import-route check page: trace, matched route and waypoints on OpenStreetMap tiles (opens in a browser).

    Coordinates are WGS84 (lon, lat); waypoints are {name, lat, lon}. The browser loads the map tiles."""
    import html

    data = {
        "trace": [[lat, lon] for lon, lat in trace_ll],
        "route": [[lat, lon] for lon, lat in route_ll],
        "waypoints": [{"name": w["name"], "lat": w["lat"], "lon": w["lon"]} for w in waypoints],
        "marks": [
            {"name": m["name"], "lat": m["lat"], "lon": m["lon"], "color": MARK_COLORS.get(m["kind"], "#ffb000")}
            for m in marks or []
        ],
    }
    payload = json.dumps(data).replace("</", "<\\/")
    page = f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{html.escape(title or "import-route")}</title>
<link rel="stylesheet" href="{LEAFLET}/leaflet.css">
<script src="{LEAFLET}/leaflet.js"></script>
<style>html,body,#map{{height:100%;margin:0}} .lbl{{background:#fff;border:1px solid #333;padding:0 3px;font:bold 12px sans-serif}}</style>
</head><body><div id="map"></div><script>
const d = {payload};
const map = L.map("map");
L.tileLayer("https://tile.openstreetmap.org/{{z}}/{{x}}/{{y}}.png", {{maxZoom: 19,
  attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'}}).addTo(map);
const route = L.polyline(d.route, {{color: "#1f77b4", weight: 6, opacity: 0.6}}).addTo(map).bindTooltip("route (OSM)");
L.polyline(d.trace, {{color: "#d62728", weight: 2, dashArray: "6 4"}}).addTo(map).bindTooltip("trace");
d.waypoints.forEach((w, i) => {{
  const c = i === 0 ? "#2ca02c" : i === d.waypoints.length - 1 ? "#000" : "#ff7f0e";
  L.circleMarker([w.lat, w.lon], {{radius: 7, color: "#fff", weight: 2, fillColor: c, fillOpacity: 1}}).addTo(map)
    .bindTooltip((i + 1) + ". " + w.name, {{permanent: true, direction: "right", className: "lbl"}});
}});
d.marks.forEach(m => {{
  L.circleMarker([m.lat, m.lon], {{radius: 6, color: "#fff", weight: 2, fillColor: m.color, fillOpacity: 1}}).addTo(map)
    .bindTooltip(m.name, {{permanent: true, direction: "left", className: "lbl"}});
}});
map.fitBounds(route.getBounds().pad(0.1));
L.control.scale({{imperial: false}}).addTo(map);
</script></body></html>
"""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, encoding="utf-8")
    return out
