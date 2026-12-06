"""Terrain (DTM) providers, highest resolution first: national ones, then Copernicus DEM (30 m, anywhere) where
none serves."""

from . import copernicus_dem, estonia_maaruum, ign_lidarhd, wales_lidar  # noqa: F401
