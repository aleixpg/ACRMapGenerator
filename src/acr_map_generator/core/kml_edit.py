"""Route files written back as KML with stages' placemarks replaced (the GUI's edits).

From a KML or KMZ the document is kept as it is (folders, styles, notes, other placemarks): only the placemarks of
the edited stages are removed and the new ones added, in the stage's folder (or, for a stage that is a named line,
at the top with the stage code: "SS1 start"). A GPX or GeoJSON file becomes a new KML: one folder per stage with
its line ("route") and placemarks.
"""

from __future__ import annotations

import io
import os
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path

from .trace import Mark, StageEntry, TraceError, TraceFile, _base, pick_trace, stage_entries

KML_NS = "http://www.opengis.net/kml/2.2"
for _prefix, _uri in {
    "": KML_NS,
    "gx": "http://www.google.com/kml/ext/2.2",
    "atom": "http://www.w3.org/2005/Atom",
    "xal": "urn:oasis:names:tc:ciq:xsdschema:xAL:2.0",
}.items():
    ET.register_namespace(_prefix, _uri)


def _k(tag: str) -> str:
    return f"{{{KML_NS}}}{tag}"


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


@dataclass
class StageEdit:
    label: str  # the stage, as stage_labels() names it
    marks: list[Mark] | None = None  # its placemarks now (None: unchanged)
    coords: list[tuple[float, float]] | None = None  # its line now, lon / lat (None: unchanged)


def _placemark(name: str, lon: float, lat: float) -> ET.Element:
    pm = ET.Element(_k("Placemark"))
    ET.SubElement(pm, _k("name")).text = name
    pt = ET.SubElement(pm, _k("Point"))
    ET.SubElement(pt, _k("coordinates")).text = f"{lon:.7f},{lat:.7f},0"
    return pm


def _point_of(pm: ET.Element) -> tuple[float, float] | None:
    """The placemark's Point (lon, lat), or None for a line or anything else."""
    pt = next((g for g in pm.iter() if _local(g.tag) == "Point"), None)
    coords = next((c for c in pt if _local(c.tag) == "coordinates"), None) if pt is not None else None
    try:
        lon, lat = (float(v) for v in (coords.text or "").split(",")[:2])
    except (AttributeError, ValueError):
        return None
    return lon, lat


def _name(el: ET.Element) -> str:
    c = next((c for c in el if _local(c.tag) == "name"), None)
    return (c.text or "").strip() if c is not None else ""


def _folders(el: ET.Element, path: str = ""):
    """(Folder element, folder path) like trace._placemarks names them."""
    for c in el:
        tag = _local(c.tag)
        if tag == "Folder":
            p = f"{path}/{_name(c) or 'folder'}" if path else (_name(c) or "folder")
            yield c, p
            yield from _folders(c, p)
        elif tag in ("Document", "kml"):
            yield from _folders(c, path)


def _placemarks(el: ET.Element, folder: str = ""):
    """(Placemark, folder path), as trace._placemarks walks them."""
    for c in el:
        tag = _local(c.tag)
        if tag == "Placemark":
            yield c, folder
        elif tag == "Folder":
            name = _name(c) or "folder"
            yield from _placemarks(c, f"{folder}/{name}" if folder else name)
        elif tag in ("Document", "kml"):
            yield from _placemarks(c, folder)


LINE_TAGS = ("LineString", "Track", "MultiGeometry", "MultiTrack")


def _replace_line(root: ET.Element, parents: dict, entry: StageEntry, coords) -> None:
    """The stage's line placemark(s) become one placemark with a LineString of `coords`."""
    found = []
    for pm, folder in _placemarks(root):
        if folder != entry.line.folder or not any(_local(g.tag) in ("LineString", "Track") for g in pm.iter()):
            continue
        if entry.alone or _base(_name(pm)) == _base(entry.line.name):
            found.append(pm)
    if not found:
        raise TraceError(f"the line of {entry.label!r} was not found in the file")
    first, rest = found[0], found[1:]
    for g in [g for g in first if _local(g.tag) in LINE_TAGS]:
        first.remove(g)
    ls = ET.SubElement(first, _k("LineString"))
    ET.SubElement(ls, _k("tessellate")).text = "1"
    ET.SubElement(ls, _k("coordinates")).text = " ".join(f"{lon:.7f},{lat:.7f},0" for lon, lat in coords)
    for pm in rest:
        parents[pm].remove(pm)


def _main_member(z: zipfile.ZipFile) -> zipfile.ZipInfo:
    """A KMZ's main document: doc.kml by convention, else the first .kml at the top level (as trace.read_kmz)."""
    kmls = [i for i in z.infolist() if i.filename.lower().endswith(".kml")]
    return next((i for i in kmls if i.filename.lower() == "doc.kml"), None) or min(
        kmls, key=lambda i: (i.filename.count("/"), i.filename)
    )


def _kml_bytes(tf: TraceFile) -> bytes:
    if tf.format == "kmz":
        with zipfile.ZipFile(tf.path) as z:
            return z.read(_main_member(z))
    return tf.path.read_bytes()


def _edited_document(tf: TraceFile, edits: list[StageEdit]) -> ET.ElementTree:
    root = ET.fromstring(_kml_bytes(tf))
    entries = {e.label: e for e in stage_entries(tf)}
    parents = {c: p for p in root.iter() for c in p}
    doc = root if _local(root.tag) == "Document" else next((c for c in root if _local(c.tag) == "Document"), root)
    folders = dict((p, f) for f, p in _folders(root))
    for ed in edits:
        entry = entries[ed.label]
        if ed.coords is not None:
            _replace_line(root, parents, entry, ed.coords)
        if ed.marks is None:
            continue
        old = pick_trace(tf, pick=ed.label).marks
        # the stage's placemarks as they were: same name, same point
        for pm in [pm for pm in root.iter() if _local(pm.tag) == "Placemark"]:
            pt = _point_of(pm)
            if pt is None:
                continue
            if any(_name(pm) == m.name and abs(pt[0] - m.lon) < 1e-6 and abs(pt[1] - m.lat) < 1e-6 for m in old):
                parents[pm].remove(pm)
        if entry.alone:
            home, prefix = folders[entry.line.folder], ""
        else:
            home, prefix = doc, f"{entry.code} "
        for m in ed.marks:
            name = m.name if not prefix or m.name.casefold().startswith(prefix.casefold()) else prefix + m.name
            home.append(_placemark(name, m.lon, m.lat))
    return ET.ElementTree(root)


def _new_document(tf: TraceFile, edits: list[StageEdit]) -> ET.ElementTree:
    by_label = {e.label: e.marks for e in edits if e.marks is not None}
    lines = {e.label: e.coords for e in edits if e.coords is not None}
    root = ET.Element(_k("kml"))
    doc = ET.SubElement(root, _k("Document"))
    ET.SubElement(doc, _k("name")).text = tf.document or tf.path.stem
    for entry in stage_entries(tf):
        folder = ET.SubElement(doc, _k("Folder"))
        ET.SubElement(folder, _k("name")).text = entry.label
        line = ET.SubElement(folder, _k("Placemark"))
        ET.SubElement(line, _k("name")).text = "route"
        ls = ET.SubElement(line, _k("LineString"))
        coords = lines.get(entry.label, entry.line.coords)
        ET.SubElement(ls, _k("coordinates")).text = " ".join(f"{lon:.7f},{lat:.7f},0" for lon, lat in coords)
        marks = by_label.get(entry.label, pick_trace(tf, pick=entry.label).marks)
        for m in marks:
            words = m.name.split()
            plain = " ".join(words[1:]) if len(words) > 1 and words[0].casefold() == entry.code.casefold() else m.name
            folder.append(_placemark(plain, m.lon, m.lat))
    return ET.ElementTree(root)


def _document(tf: TraceFile, edits: list[StageEdit]) -> bytes:
    known = {e.label for e in stage_entries(tf)}
    for ed in edits:
        if ed.label not in known:
            raise TraceError(f"no stage {ed.label!r} in {tf.path.name}")
    tree = _edited_document(tf, edits) if tf.format in ("kml", "kmz") else _new_document(tf, edits)
    ET.indent(tree, space="  ")
    buf = io.BytesIO()
    tree.write(buf, encoding="utf-8", xml_declaration=True)
    return buf.getvalue()


def save_kml(tf: TraceFile, edits: list[StageEdit], out: str | Path) -> Path:
    """Write the route file with the edited stages to `out`: a .kml, or a .kmz when the file is one (its other
    members, e.g. icons, are kept). Written to a temporary file first, then moved in place, so `out` may be the
    file itself."""
    out = Path(out)
    suffix = out.suffix.lower()
    if suffix not in (".kml", ".kmz") or (suffix == ".kmz" and tf.format != "kmz"):
        raise TraceError(
            f"{out.name}: the edited route file is written as .kml" + (" or .kmz" if tf.format == "kmz" else "")
        )
    doc = _document(tf, edits)
    tmp = out.with_name(out.name + ".tmp")
    if suffix == ".kml":
        tmp.write_bytes(doc)
    else:
        with zipfile.ZipFile(tf.path) as src, zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as dst:
            member = _main_member(src)
            for info in src.infolist():
                dst.writestr(info, doc if info.filename == member.filename else src.read(info))
    os.replace(tmp, out)
    return out
