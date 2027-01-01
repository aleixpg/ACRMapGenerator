"""Canopy height of Switzerland: swisstopo's surface model (swissSURFACE3D Raster, 0.5 m: tree tops, roofs) minus its
terrain model (swissALTI3D). Tiles, terms: sources/swisstopo.py."""

from __future__ import annotations

import tempfile
from pathlib import Path

from ...core import warp
from ...core.area import Area
from ...core.registry import SourceInfo, register
from ..swisstopo import ATTRIBUTION, ENVELOPE, LICENCE, SURFACE, TERMS, TERRAIN, rasters


class SwitzerlandCanopy:
    info = SourceInfo(
        id="ch_swisstopo_chm",
        kind="canopy",
        title="swisstopo canopy height (Switzerland, swissSURFACE3D Raster - swissALTI3D, 0.5 m)",
        coverage="Switzerland",
        licence=LICENCE,
        attribution=ATTRIBUTION,
        url=TERMS,
        country="CH",
        envelope=ENVELOPE,
    )

    def covers(self, area: Area) -> bool:
        return self.info.covers(area)

    def fetch(self, area: Area, out_dir: Path) -> Path:
        raise NotImplementedError("canopy is fetched along the route only: process/canopy.py")

    def fetch_bbox(
        self, bbox: tuple[float, float, float, float], res: float, out: Path, crs: str, quiet: bool = True
    ) -> Path:
        with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
            grids = []
            for name, collection in (("surface", SURFACE), ("terrain", TERRAIN)):
                urls = rasters(collection, bbox, res, crs)
                if not urls:
                    raise warp.NoData(f"no swisstopo {name} tile over {bbox} ({crs}): outside Switzerland?")
                grids.append(warp.write_grid(urls, bbox, res, crs, Path(tmp) / f"{name}.tif", workers=4))
            return warp.difference(*grids, out)


register(SwitzerlandCanopy())
