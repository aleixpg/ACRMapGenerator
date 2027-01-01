"""GUGiK canopy height of Poland, 1 m: its surface model (NMPT: tree tops, roofs) minus its terrain model (NMT). Terms, and
where it is used: sources/terrain/poland_gugik.py. The surface model's server can take minutes for each request, however
small (#550): the tiles of a stage are asked for together (fetch_bboxes)."""

from __future__ import annotations

import tempfile
from pathlib import Path

from ...core import warp
from ...core.area import Area
from ...core.registry import SourceInfo, register
from ..terrain.poland_gugik import ATTRIBUTION, ENVELOPE, HOSTS, LICENCE, NMPT, NMT, PAGE, WINDOW, grid

Box = tuple[float, float, float, float]
MARGIN = 10  # cells: what grid() asks for around a box, and more


def blocks(boxes: list[tuple[Box, Path]], side: float) -> list[tuple[Box, list[tuple[Box, Path]]]]:
    """The boxes put together, each block's own box at most `side` m a side (one box alone may be larger)."""
    out: list[tuple[Box, list[tuple[Box, Path]]]] = []
    for box, f in boxes:
        for i, (b, held) in enumerate(out):
            u = (min(b[0], box[0]), min(b[1], box[1]), max(b[2], box[2]), max(b[3], box[3]))
            if u[2] - u[0] <= side and u[3] - u[1] <= side:
                out[i] = (u, [*held, (box, f)])
                break
        else:
            out.append((box, [(box, f)]))
    return out


class PolandCanopy:
    info = SourceInfo(
        id="pl_gugik_chm",
        kind="canopy",
        title="GUGiK canopy height (Poland, NMPT - NMT, 1 m)",
        coverage="Poland (the servers seem to answer only from the EU)",
        licence=LICENCE,
        attribution=ATTRIBUTION,
        url=PAGE,
        country="PL",
        envelope=ENVELOPE,
        hosts=HOSTS,
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("canopy is fetched along the route only: process/canopy.py")

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, quiet: bool = True
    ) -> Path:
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            surface = grid(NMPT, bbox, res, crs, Path(tmp) / "nmpt.tif")
            ground = grid(NMT, bbox, res, crs, Path(tmp) / "nmt.tif")
            return warp.difference(surface, ground, out)

    def fetch_bboxes(self, boxes: list[tuple[Box, Path]], res: float, crs: str) -> None:
        """The files of several boxes, asked for in as few requests as the window allows. A block's files are written once
        it is all there."""
        found = blocks(boxes, (WINDOW - MARGIN) * max(res, 1.0))
        for n, (around, held) in enumerate(found, 1):
            w, h = around[2] - around[0], around[3] - around[1]
            print(
                f"  canopy: asking for {w:.0f} x {h:.0f} m at once ({n}/{len(found)}): can take several minutes",
                flush=True,
            )
            with tempfile.TemporaryDirectory(dir=held[0][1].parent) as tmp:
                try:
                    whole = self.fetch_bbox(around, res, Path(tmp) / "block.tif", crs)
                except warp.NoData:  # the sea
                    whole = None
                for box, f in held:
                    try:
                        warp.write_grid([whole] if whole else [], box, res, crs, f)
                    except warp.NoData:
                        warp.write_empty(f, box, res, crs)


register(PolandCanopy())
