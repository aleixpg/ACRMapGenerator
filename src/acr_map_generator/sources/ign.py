"""The parts of France that IGN's data comes in (Etalab Licence Ouverte 2.0), each in its own projection: what the IGN
providers (terrain, canopy, point cloud, imagery, land use) need to know of one. All are on the same services of the
Géoplateforme, so another territory with LiDAR HD there is one more Territory in TERRITORIES."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Territory:
    name: str  # as in "IGN aerial (France)"
    coverage: str  # SourceInfo.coverage
    country: str  # ISO 3166-1 alpha-2: an overseas department has its own
    envelope: tuple[float, float, float, float]  # WGS84 (west, south, east, north)
    crs: str  # what the data is in, and the services are asked in
    grid: str  # that CRS in the names of the elevation layers
    suffix: str = ""  # of the providers' ids; the mainland's have none

    @property
    def region(self) -> str:
        """The border (core/borders.py) where it is not the country's: Natural Earth draws an overseas department as
        a part of France, so France's border has it; the envelope tells which part."""
        return "" if self.country == "FR" else "FR"

    def elevation(self, model: str) -> str:
        """The WMS-R layer of a LiDAR HD model: "MNT" the terrain, "MNH" the height above it."""
        return f"IGNF_LIDAR-HD_{model}_ELEVATION.ELEVATIONGRIDCOVERAGE.{self.grid}"


# Rough envelope of metropolitan France + Corsica. Actual LiDAR HD coverage is checked at fetch time: uncovered cells
# come back as nodata.
MAINLAND = Territory("France", "France incl. Corsica", "FR", (-5.5, 41.3, 9.7, 51.2), "EPSG:2154", "LAMB93")
REUNION = Territory(
    "La Réunion", "La Réunion", "RE", (55.18, -21.42, 55.88, -20.84), "EPSG:2975", "RGR92UTM40S", "_re"
)  # fmt: skip
TERRITORIES = (MAINLAND, REUNION)
