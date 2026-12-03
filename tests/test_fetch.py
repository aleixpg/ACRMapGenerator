"""Fetch (step 1): what a stage's data covers for its line as it is now."""

import json

from acr_map_generator import builds, pipeline
from acr_map_generator.core import route_store
from acr_map_generator.core.stage import load_stage


def test_fetch_view_none_then_current_then_the_stretch_moved(example_location, monkeypatch):
    folder = example_location("ss1")
    line = route_store.read_line(folder)
    # no data yet: the whole line is missing
    v = builds.fetch_view("x_t", line)
    assert v["state"] == "none" and len(v["missing"]) == 1

    # the data fetched around this line: nothing missing
    st = load_stage("x_t")
    reach = st.area.data_dir / "reach" / "reach.geojson"
    reach.parent.mkdir(parents=True, exist_ok=True)
    coords = [list(p) for p in st.reach]
    reach.write_text(json.dumps({"features": [{"geometry": {"coordinates": coords}}]}), encoding="utf-8")
    monkeypatch.setattr(pipeline, "status", lambda s: [{"step": n, "state": "ok"} for n in pipeline.FETCH_STEPS])
    v = builds.fetch_view("x_t", line)
    assert (v["state"], v["missing"], v["todo"]) == ("current", [], [])
    assert [r["step"] for r in v["steps"]] == list(pipeline.FETCH_STEPS)
    assert v["have"] == list(pipeline.FETCH_STEPS)  # what the views are made from

    # a stretch moved about 25 m (not saved yet): that stretch has no data
    moved = [(lon + (0.0003 if 100 <= i < 120 else 0.0), lat) for i, (lon, lat) in enumerate(line)]
    v = builds.fetch_view("x_t", moved)
    assert v["state"] == "update" and v["missing"]
    assert all(len(seg) > 1 for seg in v["missing"])


def test_fetch_runs_the_data_steps_and_the_centre_line_only():
    names = pipeline._closure(list(pipeline.FETCH_STEPS))
    assert set(names) == set(pipeline.FETCH_STEPS) and "centreline" in names
    assert not {"surface", "package", "stage_ir"} & set(names)


def test_providers_load_once_for_every_thread(monkeypatch):
    # the app calls from several threads: none may see the providers half registered
    import threading

    from acr_map_generator.core import registry

    monkeypatch.setattr(registry, "_loaded", False)
    seen = []
    threads = [threading.Thread(target=lambda: seen.append(len(registry.providers("terrain")))) for _ in range(8)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    assert seen and min(seen) > 0
