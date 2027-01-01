"""Terrain (DTM) providers, highest resolution first: national ones, then Copernicus DEM (30 m, anywhere) where
none serves."""

from . import (  # noqa: F401
    copernicus_dem,
    estonia_maaruum,
    icgc_met,
    ign_lidarhd,
    japan_gsi,
    poland_gugik,
    spain_mdt,
    spain_mdt50,
    switzerland_swisstopo,
    wales_lidar,
)
