"""Wales: its own 1 m LiDAR before Copernicus, for terrain and canopy (no network)."""

from acr_map_generator.core import registry
from acr_map_generator.core.area import Area


def test_wales_uses_its_own_lidar():
    hafren = Area("w", "w", -3.72, 52.44, -3.64, 52.50, "EPSG:27700", 1.0)
    assert registry.select("terrain", hafren).info.id == "wales_lidar_dtm"
    assert registry.select("canopy", hafren).info.id == "wales_lidar_chm"
    assert registry.country_at(-3.68, 52.47) == "GB"
    dartmoor = Area("e", "e", -4.0, 50.5, -3.9, 50.6, "EPSG:27700", 1.0)  # England: none of its own yet
    assert registry.select("terrain", dartmoor).info.id == "copernicus_dem30"


def test_western_england_is_not_given_the_welsh_lidar():
    """The box around Wales has it too, where the files are empty: the Fetch failed."""
    for lon, lat in [(-2.83, 52.55), (-2.72, 52.06), (-2.89, 53.19), (-3.03, 52.42), (-2.98, 53.4), (-2.76, 51.28)]:
        there = Area("e", "e", lon - 0.03, lat - 0.02, lon + 0.03, lat + 0.02, "EPSG:27700", 1.0)
        assert registry.select("terrain", there).info.id == "copernicus_dem30"
        assert "wales_lidar_chm" not in [p.info.id for p in registry.providers("canopy") if p.covers(there)]
    for lon, lat in [(-4.4, 53.3), (-5.1, 51.85), (-3.15, 52.56), (-3.0, 53.05), (-3.18, 51.48)]:
        there = Area("w", "w", lon - 0.03, lat - 0.02, lon + 0.03, lat + 0.02, "EPSG:27700", 1.0)
        assert registry.select("terrain", there).info.id == "wales_lidar_dtm"
