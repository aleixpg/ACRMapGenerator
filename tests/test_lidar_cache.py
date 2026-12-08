"""The point cloud cache: one per project (<project>/_lidar/), shared by its stages; a stage's own from before is
moved in (core.stage.pointcloud_cache)."""

from __future__ import annotations

from acr_map_generator.core.area import Area
from acr_map_generator.core.stage import pointcloud_cache


def _area(root):
    return Area("a", "a", 1.0, 41.0, 1.1, 41.1, "EPSG:25831", 1.0, root=root)


def test_stages_of_a_project_share_one_cache(tmp_path):
    a = pointcloud_cache(_area(tmp_path / "proj" / "ss1" / "build"))
    b = pointcloud_cache(_area(tmp_path / "proj" / "ss2" / "build"))
    assert a == b == tmp_path / "proj" / "_lidar"
    assert pointcloud_cache(_area(tmp_path / "proj" / "_draw")) == tmp_path / "proj" / "_draw" / "pointcloud" / "cache"


def test_a_stages_own_cache_is_moved_in(tmp_path):
    shared = tmp_path / "proj" / "_lidar"
    shared.mkdir(parents=True)
    (shared / "both.laz").write_bytes(b"s" * 100)
    (shared / "cut.laz.part").write_bytes(b"p" * 10)  # a download cut short, of a file the stage had whole
    old = tmp_path / "proj" / "ss1" / "build" / "pointcloud" / "cache"
    (old / "chunks").mkdir(parents=True)
    (old / "both.laz").write_bytes(b"o" * 100)  # the shared one has it: deleted
    (old / "cut.laz").write_bytes(b"c" * 50)
    (old / "half.laz.part").write_bytes(b"h" * 5)
    (old / "chunks" / "a.bin").write_bytes(b"b")
    (shared / "half.laz").write_bytes(b"w" * 40)  # whole in the shared one: the stage's part of it goes
    assert pointcloud_cache(_area(tmp_path / "proj" / "ss1" / "build")) == shared
    assert not old.exists()
    assert (shared / "both.laz").read_bytes() == b"s" * 100
    assert (shared / "cut.laz").read_bytes() == b"c" * 50 and not (shared / "cut.laz.part").exists()
    assert not (shared / "half.laz.part").exists()
    assert (shared / "chunks" / "a.bin").read_bytes() == b"b"
