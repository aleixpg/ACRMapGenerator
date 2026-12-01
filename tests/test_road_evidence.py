"""Road evidence for the centre line: the point cloud's intensity strip, and the road-under-trees test."""

import re

import numpy as np

from acr_map_generator.process import centreline as c


def _grid(profile):
    offs = np.arange(-c.HALF, c.HALF + 1e-9, c.D_OFF)
    return offs, np.tile(profile(offs), (5, 1)).astype(float)


def test_dark_strip_is_the_road():
    # asphalt 6 m wide at +2 m, grass (twice as bright) elsewhere
    offs, inten = _grid(lambda o: np.where(np.abs(o - 2.0) <= 3.0, 600.0, 1200.0))
    bonus = c._intensity_bonus(inten)
    assert bonus[0, np.argmin(np.abs(offs - 2.0))] == 1.0  # the strip's middle earns the full bonus
    full = offs[bonus[0] == 1.0]
    assert full.min() >= -1.0 and full.max() <= 5.0  # and only places on the strip do
    assert bonus[0, np.argmin(np.abs(offs + 8.0))] == 0.0  # in the field


def test_light_strip_counts_too():
    offs, inten = _grid(lambda o: np.where(np.abs(o) <= 2.5, 1500.0, 1000.0))  # gravel lighter than both sides
    bonus = c._intensity_bonus(inten)
    assert abs(offs[int(np.argmax(bonus[0]))]) <= 1.0
    assert bonus[0].max() == 1.0


def test_field_edge_is_not_a_road():
    _, inten = _grid(lambda o: np.where(o < 0, 700.0, 1300.0))  # two fields, no strip
    assert c._intensity_bonus(inten).max() == 0.0


def test_no_points_no_bonus():
    _, inten = _grid(lambda o: np.full_like(o, np.nan))
    assert c._intensity_bonus(inten).max() == 0.0
    # half the window without ground points: not enough to judge
    offs, inten = _grid(lambda o: np.where(np.abs(o) <= 2.0, np.nan, 1200.0))
    assert c._intensity_bonus(inten)[0, np.argmin(np.abs(offs))] == 0.0


def test_manual_round_trip(tmp_path, monkeypatch):
    import shutil
    from pathlib import Path

    from acr_map_generator import builds
    from acr_map_generator.core import stage as stage_mod

    src = (
        Path(__file__).resolve().parents[1] / "examples" / "fr_la_fauge" / "stages" / "fr_la_fauge_ss3.toml"
    )  # no hand-drawn stretch
    shutil.copy(src, tmp_path / "t.toml")
    before = (tmp_path / "t.toml").read_text(encoding="utf-8")
    monkeypatch.setattr(stage_mod, "STAGES_DIR", tmp_path)
    builds.set_manual("t", [[[3.09, 44.87], [3.091, 44.871], [3.092, 44.8715]]])
    cfg = stage_mod.parse_stage((tmp_path / "t.toml").read_text(encoding="utf-8"), "t.toml")
    assert [list(p) for p in cfg.centreline.manual[0].points] == [[3.09, 44.87], [3.091, 44.871], [3.092, 44.8715]]
    builds.set_manual("t", [])  # none: the file is as it was
    assert (tmp_path / "t.toml").read_text(encoding="utf-8") == before


def test_catmull_rom_passes_through_the_points():
    pts = np.array([[0.0, 0.0], [10.0, 0.0], [20.0, 10.0], [20.0, 30.0]])
    curve = c._catmull_rom(pts)
    for p in pts:
        assert np.hypot(*(curve - p).T).min() < 1e-6
    # smooth: no step longer than a fraction of a segment
    assert np.hypot(*np.diff(curve, axis=0).T).max() < 2.0


def test_hand_drawn_stretches_may_share_a_point():
    """Two edits either side of one vertex make two stretches joined at that vertex: both are used."""
    from types import SimpleNamespace

    from pyproj import Transformer

    inv = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)
    x0, y0 = 700000.0, 6420000.0
    xy = np.column_stack([x0 + np.arange(0, 400, 1.0), np.full(400, y0)])
    ll = lambda x, y: inv.transform(x0 + x, y0 + y)  # noqa: E731
    first = SimpleNamespace(points=[ll(100, 0), ll(150, 3), ll(200, 0)])
    second = SimpleNamespace(points=[ll(200, 0), ll(250, -3), ll(300, 0)])  # starts where the first ends
    stage = SimpleNamespace(
        config=SimpleNamespace(centreline=SimpleNamespace(manual=[first, second])),
        area=SimpleNamespace(crs="EPSG:2154"),
    )
    out, src, man = c._manual(stage, xy)
    assert np.isclose(out[man][:, 1] - y0, 3, atol=0.3).any() and np.isclose(out[man][:, 1] - y0, -3, atol=0.3).any()
    assert np.all(np.diff(src) >= 0)  # in road order, no step back


def test_a_moved_end_of_the_line_is_its_end():
    """The app's last vertex dragged back and aside: the line ends where it was dropped, with nothing after it."""
    from types import SimpleNamespace

    from pyproj import Transformer

    inv = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)
    x0, y0 = 700000.0, 6420000.0
    xy = np.column_stack([x0 + np.arange(0, 400, 1.0), np.full(400, y0)])
    ll = lambda x, y: inv.transform(x0 + x, y0 + y)  # noqa: E731
    end = SimpleNamespace(points=[ll(300, 0), ll(350, 1), ll(390, 4)])  # was (399, 0)
    stage = SimpleNamespace(
        config=SimpleNamespace(centreline=SimpleNamespace(manual=[end])), area=SimpleNamespace(crs="EPSG:2154")
    )
    out, _, man = c._manual(stage, xy)
    assert man[-1] and np.allclose(out[-1] - [x0, y0], [390, 4], atol=0.5)


def test_the_route_line_from_the_built_one_keeps_its_bends(monkeypatch):
    from acr_map_generator import builds

    # a straight 300 m, then a quarter circle of 50 m radius, as the build's points every metre
    t = np.radians(np.linspace(0, 90, 80))
    x = np.r_[np.arange(0, 300.0), 300 + 50 * np.sin(t)]
    y = np.r_[np.zeros(300), 50 - 50 * np.cos(t)]
    k = 111320.0
    lat0 = 44.9
    lon = 3.0 + x / (k * np.cos(np.radians(lat0)))
    lat = lat0 + y / k
    monkeypatch.setattr(
        builds, "built_view", lambda sid: {"built": True, "line": {"lon": lon.tolist(), "lat": lat.tolist()}}
    )
    line = builds.built_route_line("x")
    assert line[0] == [round(lon[0], 7), round(lat[0], 7)] and line[-1] == [round(lon[-1], 7), round(lat[-1], 7)]
    assert len(line) < 40  # the straight is two points; the bend a few
    on_straight = [p for p in line if p[1] < lat0 + 0.1 / k]
    assert len(on_straight) <= 3
    monkeypatch.setattr(builds, "built_view", lambda sid: {"built": False})
    assert builds.built_route_line("x") is None


def test_a_surface_tag_changes_the_surface_step(tmp_path, monkeypatch):
    """The surface step labels the road with the stage file's surfaces: changing them makes it stale."""
    import shutil
    from pathlib import Path

    from acr_map_generator import pipeline
    from acr_map_generator.core import stage as stage_mod

    stages = tmp_path / "stages"
    stages.mkdir()
    src = Path(__file__).resolve().parents[1] / "examples" / "fr_la_fauge" / "stages" / "fr_la_fauge_ss1.toml"
    shutil.copy(src, stages / "t.toml")
    monkeypatch.setattr(stage_mod, "STAGES_DIR", stages)
    before = pipeline._surface_params(stage_mod.load_stage("t"))
    text = (stages / "t.toml").read_text(encoding="utf-8")
    (stages / "t.toml").write_text(
        re.sub(r'^surface = "\w+"', 'surface = "Sand"', text, count=1, flags=re.M), encoding="utf-8"
    )
    after = pipeline._surface_params(stage_mod.load_stage("t"))
    assert before != after
