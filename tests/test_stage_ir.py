"""Stage IR: the stretch of road built around the timing points (no stage, plain numbers)."""

from acr_map_generator.export.stage_ir import RUN_OUT, RUN_UP, kept_road


def test_road_after_the_stop_is_capped():
    # Perafort SS7: the line runs on 11 km past the stop; only RUN_OUT of it is built
    assert kept_road(34820.9, 250.6, 23500.0, True, 23710.0) == (0.0, 23710.0 + RUN_OUT)


def test_line_end_and_run_up_without_timing():
    assert kept_road(5000.0, 300.0, 4900.0, False, None) == (300.0 - RUN_UP, 5000.0)  # finish near the line end
    assert kept_road(5000.0, 50.0, 4000.0, False, None) == (0.0, 4000.0 + RUN_OUT)  # run-up cut at the line start
    assert kept_road(5000.0, 300.0, 4800.0, True, 4950.0) == (0.0, 5000.0)  # stop 50 m before the line end


def test_the_terrain_is_lighter_only_for_a_stage_over_the_budget(capsys):
    from acr_map_generator.export.stage_ir import fit_terrain
    from acr_map_generator.export.terrain_mesh import ZONES_LIGHT, ZONES_LONG

    calls = []

    def make(n_light, n_long):
        def build(zones):
            calls.append(zones)
            n = n_light if zones == ZONES_LIGHT else n_long
            return None, {"terrain": [(0, 1, 2)] * n}

        return build

    _, prims = fit_terrain(make(100, 40), budget=100)  # within the budget: the 4 m ground, built once
    assert calls == [ZONES_LIGHT] and len(prims["terrain"]) == 100
    calls.clear()
    _, prims = fit_terrain(make(101, 40), budget=100)  # over it: built again, 8 m from 60 to 200 m
    assert calls == [ZONES_LIGHT, ZONES_LONG] and len(prims["terrain"]) == 40
    assert "built again 8 m apart" in capsys.readouterr().out


def test_every_split_is_a_timing_point():
    """Four splits give six timing points, start .. finish, numbered in order (#209); none, two at 1/3 and 2/3."""
    from types import SimpleNamespace

    import numpy as np

    from acr_map_generator.export.stage_ir import _Gates, _timing

    d = np.arange(0.0, 3001.0, 10.0)
    xyz = np.zeros((len(d), 3))
    g = _Gates(d, d, xyz, xyz, xyz, xyz, xyz, np.zeros(len(d)))
    sec = SimpleNamespace(start=100.0, splits=[600.0, 1200.0, 1800.0, 2400.0], finish=2900.0)
    t = _timing(sec, g)
    assert [x["type"] for x in t] == ["start", "time", "time", "time", "time", "finish"]
    assert [x["split_id"] for x in t] == [0, 1, 2, 3, 4, 5]
    assert [x["distance_from_start"] for x in t] == [0.0, 500.0, 1100.0, 1700.0, 2300.0, 2800.0]
