"""Stage IR: the stretch of road built around the timing points (no stage, plain numbers)."""

from acr_map_generator.export.stage_ir import RUN_OUT, RUN_UP, kept_road


def test_road_after_the_stop_is_capped():
    # Perafort SS7: the line runs on 11 km past the stop; only RUN_OUT of it is built
    assert kept_road(34820.9, 250.6, 23500.0, True, 23710.0) == (0.0, 23710.0 + RUN_OUT)


def test_line_end_and_run_up_without_timing():
    assert kept_road(5000.0, 300.0, 4900.0, False, None) == (300.0 - RUN_UP, 5000.0)  # finish near the line end
    assert kept_road(5000.0, 50.0, 4000.0, False, None) == (0.0, 4000.0 + RUN_OUT)  # run-up cut at the line start
    assert kept_road(5000.0, 300.0, 4800.0, True, 4950.0) == (0.0, 5000.0)  # stop 50 m before the line end
