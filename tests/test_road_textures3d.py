"""The 3D view's roads in the game's textures: what the scene says of them (builds/ground_look.py roads) and what the page
makes of it (gui/web/road_textures3d.js), as far as it goes without a graphics card."""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from acr_map_generator.builds import ground_look, scene3d

WEB = Path(__file__).resolve().parents[1] / "src" / "acr_map_generator" / "gui" / "web"
IR = {
    "location": {"surface": "Tarmac"},
    "surface_segments": [
        {"from": 0, "to": 100, "surface": "TarmacSmooth", "style": None},
        {"from": 100, "to": 200, "surface": "GravelHard", "style": "gravel_dirt"},
    ],
    "road_line": scene3d._road_line([[float(x), 5.0, 0.0, 6.0] for x in range(201)]),
}
RUN = """
import fs from "node:fs";
import * as r from "./road_textures3d.mjs";
const roads = JSON.parse(fs.readFileSync("roads.json"));
const quad = (x0, z0, x1, z1) => [x0, 0, z0, x0, 0, z1, x1, 0, z0, x1, 0, z1];
const part = (code, ...q) => ({ code, position: quad(...q), index: [0, 1, 2, 2, 1, 3] });
const border = r.roadBorder([part("TSD+", 0, -3, 200, 3), part("GD0+", 40, 3, 60, 9), part("RoadLine", 80, 3, 100, 9), part("GRS+", 0, -9, 200, -3), part("TSD+", 0, 25, 200, 37)], roads.codes);
const at = r.roadPlaces(roads, border), names = Object.keys(roads.styles);
const place = (x, z, kind) => { const p = at(x, z, kind); return [...p.slice(0, 4), names[p[4]]]; };
const asphalt = { textures: { Base_TexColor: "A" }, scalars: { BaseTiling: 2 }, colours: { Base_Tint: [2, 2, 2, 1] } };
const gravel = { textures: { Layer1_BaseColor: "1", Layer2_BaseColor: "2" }, scalars: {}, colours: { Layer1AlbedoControls: [0.5, 0.8, 2, 0], Layer1Tile: [4, 4, 0, 0], Layer1Color: [1, 0.5, 1, 1] } };
console.log(JSON.stringify({
  places: [place(50, 2, "Tarmac"), place(150, -2, "Gravel"), place(150, 20, "Tarmac"), place(5000, 0, "Gravel")],
  border: [[20, 2], [20, -2.5], [50, 0], [500, 0], [20, 30]].map(([x, z]) => border(x, z)),
  mouth: r.roadBorder([part("TSD+", 0, -3, 20, 3), part("TSD+", 0, 3, 20, 9)], roads.codes)(10, 3),
  asphalt: r.roadLayers(roads.styles.tarmac, asphalt),
  gravel: r.roadLayers({ soils: {}, edge: null }, gravel),
  dirt: r.roadLayers(roads.styles.gravel_dirt, gravel),
  none: [r.roadLayers(roads.styles.tarmac, undefined), r.roadMaterials(null)],
}));
"""


@pytest.fixture(scope="module")
def roads():
    return ground_look.roads(IR, "tarmac_alsace")


@pytest.fixture(scope="module")
def got(tmp_path_factory, roads):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    at = tmp_path_factory.mktemp("js")
    three = json.dumps((WEB / "vendor" / "three" / "three.module.min.js").as_uri())
    for name in ("ground_textures3d", "game_models3d", "road_textures3d"):
        js = (WEB / f"{name}.js").read_text(encoding="utf-8").replace('from "three"', f"from {three}")
        (at / f"{name}.mjs").write_text(js.replace('3d.js"', '3d.mjs"'), encoding="utf-8")
    styles = ground_look.roads(IR, None)["styles"] | roads["styles"]
    (at / "roads.json").write_text(json.dumps(roads | {"styles": styles}), encoding="utf-8")
    (at / "run.mjs").write_text(RUN, encoding="utf-8")
    said = subprocess.run([node, "run.mjs"], cwd=at, capture_output=True, text=True, encoding="utf-8", check=False)
    assert said.returncode == 0, said.stderr
    return json.loads(said.stdout)


def test_each_stretch_has_its_style_and_a_side_road_its_kinds(roads):
    assert roads["spans"] == [[0, 100, "Tarmac", "tarmac_alsace"], [100, 200, "Gravel", "gravel_dirt"]]
    assert roads["kinds"] == {"Tarmac": "tarmac_alsace", "Gravel": "gravel_hard", "Snow": "gravel_hard"}
    assert set(roads["styles"]) == {"tarmac_alsace", "gravel_dirt", "gravel_hard"}
    assert roads["styles"]["gravel_hard"]["material"].endswith("GravelRoad1")  # [textured]'s own
    assert roads["codes"]["TSD+"] == "Tarmac"


def test_gravel_without_a_look_is_the_fine_one_where_most_of_it_is():
    """As installed (stage_spec.road_styles)."""

    def gravel(*metres):
        at, segs = 0, []
        for name, m in metres:
            segs.append({"from": at, "to": at + m, "surface": name})
            at += m
        return ground_look.roads(IR | {"surface_segments": segs}, "tarmac_alsace")["kinds"]["Gravel"]

    assert gravel(("TarmacSmooth", 500), ("GravelFine", 60), ("GravelHard", 50)) == "gravel_fine"
    assert gravel(("GravelFine", 60), ("GravelHard", 90)) == "gravel_hard" == gravel(("TarmacSmooth", 500))


def test_without_a_road_line_there_are_none():
    assert ground_look.roads({**IR, "road_line": []}, None) is None


def test_the_road_line_keeps_its_ends_and_its_length():
    line = scene3d._road_line([[0.0, 9.0, 0.0, 6.0], [1.0, 9.0, 0.0, 6.0], [2.0, 9.0, 0.0, 6.0], [2.5, 9.0, 0.0, 5.0]])
    assert line == [[0.0, 0.0, 6.0, 0.0], [2.0, 0.0, 6.0, 2.0], [2.5, 0.0, 5.0, 2.5]]


def test_where_a_point_is_across_the_road(got):
    on, dirt, beside, far = got["places"]
    assert on == [2, 50, 1, 0, "tarmac_alsace"]
    assert dirt == [-2, 150, 1, 0, "gravel_dirt"]
    assert beside[3] == 1 and beside[4] == "tarmac_alsace"  # tarmac beside a gravel stretch: its kind's own
    assert far == [0, 0, 6, 1, "gravel_hard"]


def test_a_road_ends_where_no_other_road_goes_on(got):
    assert got["border"] == [1, 0.5, 3, 6, 5]  # the last: 5 m inside a road 12 m wide
    assert got["mouth"] == 6  # a side road's mouth: the same surface


def test_a_road_takes_what_its_material_says(got):
    base, middle, edge = got["asphalt"]
    assert base == {"texture": "A", "tile_m": 1.175, "saturation": 1, "power": 1, "tint": [2, 2, 2]}
    assert middle is None and edge["texture"].endswith("T_Soil_Dirt_B") and edge["tint"] == [1, 1, 1]
    tracks, loose, outer = got["gravel"]
    assert tracks == {"texture": "1", "tile_m": 0.5, "saturation": 0.8, "power": 2, "tint": [0.5, 0.25, 0.5]}
    assert loose["texture"] == "2" and outer is None
    assert got["dirt"][0]["texture"].endswith("T_DirtGround_01_BC") and got["dirt"][0]["tint"][0] == pytest.approx(
        1.56 * 0.97
    )
    assert got["none"] == [[], []]
