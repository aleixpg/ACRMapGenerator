"""Road evidence for the centre line: the point cloud's intensity strip, and the road-under-trees test."""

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

    src = Path(__file__).resolve().parents[1] / "stages" / "lozere_maurines.toml"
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
