"""The stages as they were built, out to a KML file (Google Earth, Google My Maps): per stage its centre line as the
build refined it (LiDAR, hand-drawn stretches) and its start, finish and stop. Nothing else (no calls, no surface tags):
a clean map to share. The route file the app saves (<name>.acrmg.kml) is the one to work on."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from pathlib import Path

from ..core.kml_edit import set_generator

NS = "http://www.opengis.net/kml/2.2"
LINE_COLOUR = "ff00d4ff"  # aabbggrr: the app's yellow
POINT_COLOURS = {"start": "ff47a043", "finish": "ff2530d9", "stop": "ff3a3a3a"}  # aabbggrr: green, red, dark grey


def stages_kml(name: str, stages: list[dict]) -> str:
    """KML text. stages: [{name, line: [[lon, lat], ...], start, finish, stop: [lon, lat] or None}]."""
    ET.register_namespace("", NS)
    kml = ET.Element(f"{{{NS}}}kml")
    doc = ET.SubElement(kml, "Document")
    ET.SubElement(doc, "name").text = name
    ET.SubElement(doc, "description").text = "Made by ACR Map Generator: the stages' centre lines as built."
    _style(doc, "centreline", line=LINE_COLOUR)
    for kind, colour in POINT_COLOURS.items():
        _style(doc, kind, icon=colour)
    set_generator(kml, ns="")  # after the styles, before the stages (KML's order)
    for st in stages:
        folder = ET.SubElement(doc, "Folder")
        ET.SubElement(folder, "name").text = st["name"]
        pm = _placemark(folder, st["name"], "centreline")
        ls = ET.SubElement(pm, "LineString")
        ET.SubElement(ls, "tessellate").text = "1"
        ET.SubElement(ls, "coordinates").text = " ".join(f"{lon:.7f},{lat:.7f}" for lon, lat in st["line"])
        for kind in POINT_COLOURS:
            if st.get(kind):
                _point(_placemark(folder, kind, kind), st[kind])
    ET.indent(kml)
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(kml, encoding="unicode") + "\n"


def write_stages_kml(path: str | Path, name: str, stages: list[dict]) -> Path:
    path = Path(path)
    path.write_text(stages_kml(name, stages), encoding="utf-8")
    return path


def _style(doc: ET.Element, sid: str, line: str | None = None, icon: str | None = None) -> None:
    st = ET.SubElement(doc, "Style", id=sid)
    if line:
        ls = ET.SubElement(st, "LineStyle")
        ET.SubElement(ls, "color").text = line
        ET.SubElement(ls, "width").text = "4"
    if icon:
        ic = ET.SubElement(st, "IconStyle")
        ET.SubElement(ic, "color").text = icon
        h = ET.SubElement(ET.SubElement(ic, "Icon"), "href")
        h.text = "http://maps.google.com/mapfiles/kml/shapes/placemark_circle.png"


def _placemark(parent: ET.Element, name: str, style: str) -> ET.Element:
    pm = ET.SubElement(parent, "Placemark")
    ET.SubElement(pm, "name").text = name
    ET.SubElement(pm, "styleUrl").text = f"#{style}"
    return pm


def _point(pm: ET.Element, lonlat) -> None:
    ET.SubElement(ET.SubElement(pm, "Point"), "coordinates").text = f"{lonlat[0]:.7f},{lonlat[1]:.7f}"
