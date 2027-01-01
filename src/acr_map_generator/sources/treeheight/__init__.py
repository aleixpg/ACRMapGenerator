"""Tree height estimated from satellite images: only for the trees where there is no point cloud and no measured canopy
height (process/tree_heights.py). A kind of its own, not "canopy": it shows trees over most narrow roads, which would
mislead the centre line's search and the side roads' cut."""

from . import meta_chm  # noqa: F401
