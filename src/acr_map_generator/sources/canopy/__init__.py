"""Canopy height providers (vegetation height above the ground), highest resolution first; last, the canopy made from a
classified point cloud, where no canopy height model covers the stage (from_pointcloud)."""

from . import estonia_maaruum, ign_lidarhd_mnh, poland_gugik, switzerland_swisstopo, wales_lidar  # noqa: F401

# isort: split
from . import from_pointcloud  # noqa: F401  (registered last: select() takes the first that covers a stage)
