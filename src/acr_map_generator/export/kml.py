"""The stages as they were built, out to a KML file (Google Earth): per stage its centre line as the build refined
it (LiDAR, hand-drawn stretches), the start and finish, and the co-driver's calls. A new file: the route file the
stages came from is left as it is (it is the input; this is a result, made again after a new build)."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

NS = "http://www.opengis.net/kml/2.2"
LINE_COLOUR = "ff00d4ff"  # aabbggrr: the app's yellow
CALL_COLOURS = {  # aabbggrr, the app's grade colours
    "1": "ff2f2fd3", "2": "ff1e51f4", "3": "ff008cfb", "4": "ff35d8fd", "5": "ff65cc9c", "6": "ff47a043",
    "square": "ffb1355e", "hairpin": "ffaa248e",
}  # fmt: skip


def stages_kml(name: str, stages: list[dict]) -> str:
    """KML text. stages: [{name, line: [[lon, lat], ...], start: [lon, lat], finish: [lon, lat],
    calls: [{label, at: [lon, lat], severity}]}]."""
    ET.register_namespace("", NS)
    kml = ET.Element(f"{{{NS}}}kml")
    doc = ET.SubElement(kml, "Document")
    ET.SubElement(doc, "name").text = name
    ET.SubElement(
        doc, "description"
    ).text = "Made by ACR Map Generator: the centre lines the build uses, and the calls."
    _style(doc, "centreline", line=LINE_COLOUR)
    _style(doc, "start", icon="ff47a043")
    _style(doc, "finish", icon="ff2530d9")
    for sev, colour in CALL_COLOURS.items():
        _style(doc, f"call-{sev}", icon=colour, scale=0.6)
    _style(doc, "call", icon="ffaea490", scale=0.6)
    for st in stages:
        folder = ET.SubElement(doc, "Folder")
        ET.SubElement(folder, "name").text = st["name"]
        pm = _placemark(folder, "centreline", "centreline")
        ls = ET.SubElement(pm, "LineString")
        ET.SubElement(ls, "tessellate").text = "1"
        ET.SubElement(ls, "coordinates").text = " ".join(f"{lon:.7f},{lat:.7f}" for lon, lat in st["line"])
        for kind in ("start", "finish"):
            if st.get(kind):
                _point(_placemark(folder, kind, kind), st[kind])
        if st.get("calls"):
            calls = ET.SubElement(folder, "Folder")
            ET.SubElement(calls, "name").text = "calls"
            for c in st["calls"]:
                style = f"call-{c['severity']}" if c.get("severity") in CALL_COLOURS else "call"
                _point(_placemark(calls, c["label"], style), c["at"])
    ET.indent(kml)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(kml, encoding="unicode") + "\n"


def write_stages_kml(path: str | Path, name: str, stages: list[dict]) -> Path:
    path = Path(path)
    path.write_text(stages_kml(name, stages), encoding="utf-8")
    return path


def _style(doc: ET.Element, sid: str, line: str | None = None, icon: str | None = None, scale: float = 1.0) -> None:
    st = ET.SubElement(doc, "Style", id=sid)
    if line:
        ls = ET.SubElement(st, "LineStyle")
        ET.SubElement(ls, "color").text = line
        ET.SubElement(ls, "width").text = "4"
    if icon:
        ic = ET.SubElement(st, "IconStyle")
        ET.SubElement(ic, "color").text = icon
        ET.SubElement(ic, "scale").text = str(scale)
        h = ET.SubElement(ET.SubElement(ic, "Icon"), "href")
        h.text = "http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png"


def _placemark(parent: ET.Element, name: str, style: str) -> ET.Element:
    pm = ET.SubElement(parent, "Placemark")
    ET.SubElement(pm, "name").text = name
    ET.SubElement(pm, "styleUrl").text = f"#{style}"
    return pm


def _point(pm: ET.Element, lonlat) -> None:
    ET.SubElement(ET.SubElement(pm, "Point"), "coordinates").text = f"{lonlat[0]:.7f},{lonlat[1]:.7f}"
