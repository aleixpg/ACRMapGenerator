"""Aerial imagery (orthophoto) providers, highest resolution first: national aerial imagery, then Sentinel-2
(10 m, anywhere) where none serves."""

from . import ign_bdortho, sentinel2  # noqa: F401
