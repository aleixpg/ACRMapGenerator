"""Which steep slopes beside the road are rock (process/rock_slopes.py, [rock_slopes]): on made-up terrain, the stage
file's table and the Terrain step's draft, and the map's view of it. No network, no game."""

import json
import tomllib
from types import SimpleNamespace

import numpy as np
import pytest
import rasterio
from rasterio.transform import from_origin

from acr_map_generator import builds, pipeline
from acr_map_generator.core import rock_slopes as settings
from acr_map_generator.core import stage as stage_mod
from acr_map_generator.core.rock_slopes import RockSlopesConfig
from acr_map_generator.process import centreline, junctions, rock_slopes
from acr_map_generator.process.rock_slopes import (
    Slopes,
    _face_height,
    _faults,
    _filled,
    _uphill,
    even_noise,
    probability,
)

RES, TILE = 0.5, 64.0  # m: small tiles, so that the made-up stage is quick
ROAD_N = 20.0  # the road runs east along this northing, 3 m to each side


# --- the parts ---


def test_the_noise_is_even_smooth_and_the_same_everywhere():
    x, y = np.meshgrid(np.arange(0, 3000, 5.0), np.arange(4_559_000, 4_562_000, 5.0))
    u = even_noise(x, y, 7)
    share = np.histogram(u, 10, (0, 1))[0] / u.size
    assert np.abs(share - 0.1).max() < 0.01  # as much ground under any p as p
    assert np.array_equal(even_noise(x[:3, 50:60], y[:3, 50:60], 7), u[:3, 50:60])  # whatever it is asked with
    near = np.abs(even_noise(x + 0.5, y, 7) - u)
    assert np.quantile(near, 0.99) < 0.2  # no speckle from one cell to the next
    assert abs(np.corrcoef(even_noise(x, y, 8).ravel(), u.ravel())[0, 1]) < 0.05  # another seed, another field


def _ground(profile, width=80):
    """Terrain rising along the rows from the heights of a profile."""
    return np.repeat(np.asarray(profile, float)[:, None], width, 1)


def test_a_face_counts_whole_with_its_ledges():
    up = lambda m, step: np.full(round(m / step), step)  # noqa: E731
    flat = np.zeros(20)
    for ledge, height in ((2, 12.0), (8, 6.0)):  # cells: 1 m of ledge is the same face, 4 m are two
        rise = np.r_[flat, up(6, 1.0), np.zeros(ledge), up(6, 1.0), flat]
        z = _ground(np.cumsum(rise))
        steep = _ground(rise > 0).astype(bool)
        got = _face_height(z, steep, _uphill(z, RES), RES).reshape(-1, z.shape[1])[:, 20:-20]
        assert np.abs(got - height).max() <= 1.5, ledge


def test_the_higher_the_likelier():
    cfg = RockSlopesConfig(min_height_m=2, half_height_m=5)
    p = probability(np.array([1.0, 2.0, 5.0, 8.0, 30.0]), 1.0, 1.0, cfg)
    assert p == pytest.approx([0, 0, 0.5, 0.75, 1], abs=0.01)
    assert probability(np.array([5.0]), 0.5, 1.0, cfg) < 0.5 < probability(np.array([5.0]), 2.5, 1.0, cfg)
    assert probability(np.array([100.0]), 1.0, 0.2, cfg) == pytest.approx(0.2)  # too smooth to be natural, however high


def test_a_shaft_in_the_data_is_no_cliff():
    z = _ground(np.r_[np.zeros(50), np.full(50, 40.0)], 100)  # a real cliff, 40 m
    z[20:23, 30:34] = -300
    bad = _faults(z, RES)
    assert bad[20:23, 30:34].all() and bad.sum() < 100
    assert not bad[45:55].any()
    ok = ~bad
    ok[60:62] = False  # rows without any
    ok[:, :3] = False
    assert set(np.unique(_filled(z, ok))) == {0.0, 40.0}


# --- a made-up stage: a road along the foot of a slope ---


@pytest.fixture
def made_stage(tmp_path, monkeypatch):
    """(slope in degrees, height) -> a stage whose ground rises so from 4 m beyond the road's edge, three tiles."""
    rng = np.random.default_rng(1)

    def make(deg=65.0, height=15.0, rough=0.08):
        d = tmp_path / "build"
        (d / "terrain_fine").mkdir(parents=True, exist_ok=True)
        n, over = round(TILE / RES), 4  # cells, with the fetch's overlap
        size = n + 2 * over
        bumps = rng.normal(0, rough, (size, 3 * n + 2 * over))
        tiles = []
        for ix in range(3):
            north = TILE + over * RES - (np.arange(size) + 0.5) * RES
            z = np.clip((north - (ROAD_N + 7)) * np.tan(np.radians(deg)), 0, height)[:, None]
            z = (z + bumps[:, ix * n : ix * n + size]).astype(np.float32)
            t = from_origin(ix * TILE - over * RES, TILE + over * RES, RES, RES)
            f = d / "terrain_fine" / f"tile_{ix}_0.tif"
            with rasterio.open(f, "w", driver="GTiff", width=size, height=size, count=1, dtype="float32",
                               crs="EPSG:25831", transform=t, nodata=-99999.0) as w:  # fmt: skip
                w.write(z, 1)
            tiles.append({"file": f.name, "ix": ix, "iy": 0})
        index = {"res": RES, "tile_m": TILE, "tiles": tiles}
        (d / "terrain_fine" / "index.json").write_text(json.dumps(index), encoding="utf-8")
        (d / "manifest.json").write_text(
            json.dumps(
                {
                    "layers": {
                        "terrain_fine": {"file": "terrain_fine/index.json"},
                        "centreline": {"file": "terrain_fine/index.json"},  # only that it is there
                    }
                }
            ),
            encoding="utf-8",
        )
        x = np.arange(0, 3 * TILE + 1, 4.0)
        cl = np.column_stack([x, np.full(len(x), ROAD_N), np.zeros(len(x))])
        half = np.full(len(x), 3.0)
        monkeypatch.setattr(centreline, "centreline_inputs", lambda stage: {"cl": cl, "hw": (half, half), "s": x})
        monkeypatch.setattr(junctions, "side_road_lines", lambda stage, kind="junctions": [])
        sea = dict(west=-30.1, south=0.0, east=-30.0, north=0.1)  # where no land cover is served
        area = SimpleNamespace(data_dir=d, crs="EPSG:25831", name="made", root=d, sources={}, **sea)
        return SimpleNamespace(area=area, path=tmp_path / "made.toml", config=SimpleNamespace(rock_slopes=None))

    return make


def _all(slopes, cfg):
    """The stage's rock and candidates as one grid each, west to east."""
    faces = slopes.faces(cfg.min_slope_deg)
    return tuple(np.hstack([m(faces[ix, 0]) for ix in range(3)]) for m in (lambda f: f.rock(cfg), lambda f: f.steep()))


def test_a_high_slope_is_rock_a_low_or_gentle_one_is_not(made_stage):
    cfg = RockSlopesConfig()
    rock, steep = _all(Slopes(made_stage(65, 15)), cfg)
    assert steep.any() and rock.sum() > 0.8 * steep.sum()
    assert not (rock & ~steep).any()
    rock, steep = _all(Slopes(made_stage(70, 1.8)), RockSlopesConfig(min_height_m=2))
    assert steep.any() and not rock.any()
    assert not _all(Slopes(made_stage(40, 15)), cfg)[1].any()
    rock, steep = _all(Slopes(made_stage(65, 15, rough=0.0)), cfg)  # as smooth as a dam
    assert rock.sum() < 0.4 * steep.sum()


def test_the_faces_go_on_across_the_tiles(made_stage):
    heights = [f.height for f in Slopes(made_stage(65, 15)).faces(50.0).values()]
    assert all(np.median(h) == pytest.approx(13.5, abs=1.5) for h in heights)
    slopes = Slopes(made_stage(65, 4))
    rock, steep = _all(slopes, RockSlopesConfig())
    assert 0.1 < rock.sum() / steep.sum() < 0.9  # some of it, in stretches: few changes along a row of cells
    row = rock[steep.sum(1).argmax()]
    assert np.count_nonzero(np.diff(row.astype(int))) < 40
    assert np.array_equal(rock, _all(Slopes(slopes.stage), RockSlopesConfig())[0])  # the same again
    assert not np.array_equal(rock, _all(slopes, RockSlopesConfig(seed=2))[0])


def test_clear_of_the_road_the_side_roads_and_the_buildings(made_stage, monkeypatch):
    st = made_stage(65, 15)
    faces = Slopes(st).faces(50.0)
    assert min(f.edge_m.min() for f in faces.values()) > rock_slopes.ROAD_CLEAR
    before = {k: f.steep() for k, f in faces.items()}
    side = np.array([[30.0, 20.0], [30.0, 60.0]])  # up the slope
    monkeypatch.setattr(junctions, "side_road_lines", lambda stage, kind="junctions": [side])
    (st.area.data_dir / "scenery").mkdir()
    box = {"x": 96.0, "y": 30.0, "length": 10.0, "width": 6.0, "angle": 0.0}
    (st.area.data_dir / "scenery" / "buildings.json").write_text(json.dumps({"buildings": [box]}), encoding="utf-8")
    after = {k: f.steep() for k, f in Slopes(st).faces(50.0).items()}
    col = lambda e: int(e / RES)  # noqa: E731
    assert before[0, 0][:, col(28) : col(32)].any() and not after[0, 0][:, col(28) : col(32)].any()
    inside = slice(col(64 - 37.5), col(64 - 26.5)), slice(col(32 - 6), col(32 + 6))
    assert before[1, 0][inside].any() and not after[1, 0][inside].any()
    assert np.array_equal(before[2, 0], after[2, 0])


def test_less_under_the_trees(made_stage):
    st = made_stage(65, 5)
    open_ground = Slopes(st).faces(50.0)[0, 0]
    (st.area.data_dir / "scenery").mkdir()
    trees = [{"x": x, "y": 28.0, "crown_r": 4.0} for x in range(0, 33, 2)]  # over the west half of the first tile
    (st.area.data_dir / "scenery" / "trees.json").write_text(json.dumps({"trees": trees}), encoding="utf-8")
    f = Slopes(st).faces(50.0)[0, 0]
    assert (open_ground.weight == 1).all()
    assert (f.weight[f.col < 60] == rock_slopes.CROWN_WEIGHT).all() and (f.weight[f.col > 80] == 1).all()


# --- the map's view ---


def test_the_view_follows_the_settings(made_stage, monkeypatch):
    from PIL import Image

    st = made_stage(65, 5)
    view = builds.rock_slopes_view.__globals__
    monkeypatch.setitem(view, "load_stage_terrain", lambda stage_id: st)
    v = builds.rock_slopes_view("made")
    assert v["exists"] and len(v["tiles"]) == 3 and 0 < v["rock_m2"] < v["steep_m2"]
    assert builds.rock_slopes_view("made") == v  # kept
    west, east = v["tiles"][0], v["tiles"][1]
    assert west["north_east"][1] == pytest.approx(east["south_west"][1], abs=2e-5)  # side by side on the map
    # as much rock in the pictures as in the figures (the map stretches the ground: the share of it)
    cells = np.concatenate([np.asarray(Image.open(t["path"])).ravel() for t in v["tiles"]])
    assert (cells == 2).sum() / (cells > 0).sum() == pytest.approx(v["rock_m2"] / v["steep_m2"], abs=0.02)
    st.config.rock_slopes = RockSlopesConfig(half_height_m=2)
    more = builds.rock_slopes_view("made")
    assert more["version"] != v["version"] and more["rock_m2"] > v["rock_m2"]
    assert more["steep_m2"] == v["steep_m2"]


def test_no_view_before_the_build(made_stage, monkeypatch):
    st = made_stage()
    (st.area.data_dir / "manifest.json").write_text(json.dumps({"layers": {}}), encoding="utf-8")
    monkeypatch.setitem(builds.rock_slopes_view.__globals__, "load_stage_terrain", lambda stage_id: st)
    assert builds.rock_slopes_view("made") == {"stage_id": "made", "exists": False}


# --- the stage file ---

STAGE = (
    'schema = "acrmg/stage"\nversion = 1\n\n[location]\nid = "x"\nname = "X"\ncountry = "ES"\n\n'
    '[stage]\nname = "T"\n\n[route]\nsurface = "GravelHard"\n\n[terrain]\nresolution = 1.0\n'
)


@pytest.fixture
def stage_file(tmp_path, monkeypatch):
    f = tmp_path / "ss1.toml"
    f.write_text(STAGE, encoding="utf-8")
    monkeypatch.setattr(stage_mod, "stage_file_for", lambda stage_id, location_id=None: f)
    monkeypatch.setattr(stage_mod, "stage_exists", lambda stage_id: True)
    monkeypatch.setattr(stage_mod, "terrain_draft_path", lambda stage_id: tmp_path / "ss1.terrain.~draft.toml")
    return f


def test_the_settings_wait_for_save(stage_file):
    got = settings.set_settings("ss1", {"min_slope_deg": 55, "seed": 7})
    assert got["config"] == {**settings.DEFAULTS, "min_slope_deg": 55, "seed": 7}
    assert stage_file.read_text(encoding="utf-8") == STAGE  # in the Terrain draft
    stage_mod.save_terrain("ss1")
    text = stage_file.read_text(encoding="utf-8")
    assert tomllib.loads(text)["rock_slopes"] == {"min_slope_deg": 55, "seed": 7}  # only what is not the default
    assert stage_mod.StageConfig.model_validate(tomllib.loads(text)).rock_slopes.seed == 7
    settings.set_settings("ss1", {"min_slope_deg": None, "seed": None})
    stage_mod.save_terrain("ss1")
    assert stage_file.read_text(encoding="utf-8") == STAGE  # every default: the table goes


@pytest.mark.parametrize("change", [{"min_slope_deg": 20}, {"half_height_m": 1.5}, {"colour": "red"}, {"seed": -1}])
def test_refused_as_the_stage_file_would(stage_file, change):
    with pytest.raises(stage_mod.StageError):
        settings.set_settings("ss1", change)


def test_no_step_of_the_build_reads_it():
    """Only the map uses it so far: a change must not ask for a new build."""
    for step in pipeline.STEPS:
        assert not [f for f in step.code if "rock_slopes" in f], step.name
    c = stage_mod.StageConfig.model_validate(tomllib.loads(STAGE))
    of = lambda cfg: pipeline._stage_params(SimpleNamespace(config=cfg, path=stage_mod.Path("none/x.toml")))  # noqa: E731
    assert of(c) == of(c.model_copy(update={"rock_slopes": RockSlopesConfig(seed=9)}))
