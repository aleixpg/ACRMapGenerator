"""The 3D view's ground in the game's textures (gui/web/ground_textures3d.js), as far as it goes without a graphics card: the
.dds files read, which mips make one array, and the class of every surface code."""

import json
import shutil
import struct
import subprocess
from pathlib import Path

import pytest

from acr_map_generator.builds import ground_look
from acr_map_generator.native_terrain_texturing import DEFAULTS

WEB = Path(__file__).resolve().parents[1] / "src" / "acr_map_generator" / "gui" / "web"

RUN = """
import fs from "node:fs";
import * as g from "./ground_textures3d.mjs";
const read = (f) => { const b = fs.readFileSync(f); return g.parseDds(b.buffer.slice(b.byteOffset, b.byteOffset + b.length)); };
const tried = (f) => { try { read(f); return "read"; } catch (e) { return e.message; } };
const [big, small, other] = ["big.dds", "small.dds", "other.dds"].map(read);
const array = g.commonMips(new Map([["big", big], ["other", other], ["small", small]]));
const mips = (w, h) => { const out = []; for (;;) { out.push({ width: w, height: h }); if (w === 1 && h === 1) return out; w = Math.max(1, w >> 1); h = Math.max(1, h >> 1); } };
const mix = (...t) => { const a = g.commonMips(new Map(t.map(([n, w, h]) => [n, { format: "BC1", mips: mips(w, h) }]))); return [a.names, a.levels.length, a.levels[0][0].width]; };
const ng = JSON.parse(fs.readFileSync("ng.json"));
const names = Object.keys(ng.textures.classes), linings = Object.keys(ng.textures.linings);
console.log(JSON.stringify({
  sizes: big.mips.map((m) => [m.width, m.height, m.data.length]),
  array: [array.format, array.names, array.levels.map((l) => l.map((m) => m.width))],
  odd: mix(["a", 2048, 2048], ["b", 2048, 2048], ["c", 2048, 1024], ["d", 64, 64]),
  half: mix(["a", 2048, 2048], ["b", 1024, 1024], ["c", 2048, 2048]),
  none: g.commonMips(new Map()).levels,
  bad: [tried("cut.dds"), tried("html.dds"), tried("format.dds")],
  rgba: [...g.decodeBc1(small.mips[0])].slice(0, 16),
  tiny: [...g.decodeBc1(small.mips.at(-1))],
  codes: Object.fromEntries(Object.keys(ng.codes).map((c) => { const n = g.classNumber(ng, c); return [c, n === g.FLAT ? "flat" : names[n] ?? linings[n - names.length]]; })),
  unknown: names[g.classNumber(ng, "XYZ")],
  wanted: [g.wantedTextures(ng, []).length, g.wantedTextures({ ...ng, cover: null }, []).length, g.wantedTextures({ ...ng, cover: null }, ["DitchConcrete", "TSD+"]).length],
}));
"""

# red and blue ends, the row's pixels being 0, 1, 2, 3 of the palette
BLOCK = struct.pack("<HHI", 0xF800, 0x001F, 0xE4E4E4E4)


def dds(size: int, dxgi: int = 72, block: int = 8, mips: int | None = None) -> bytes:
    n = mips or size.bit_length()
    head = bytearray(148)
    fields = {0: 0x20534444, 4: 124, 12: size, 16: size, 28: n, 76: 32, 80: 4, 84: 0x30315844, 128: dxgi}
    for at, v in fields.items():
        struct.pack_into("<I", head, at, v)
    blocks = sum(max(1, (size >> i) + 3 >> 2) ** 2 for i in range(n))
    return bytes(head) + (BLOCK * (block // 8)) * blocks


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    at = tmp_path_factory.mktemp("js")
    three = json.dumps((WEB / "vendor" / "three" / "three.module.min.js").as_uri())
    js = (WEB / "ground_textures3d.js").read_text(encoding="utf-8").replace('from "three"', f"from {three}")
    (at / "ground_textures3d.mjs").write_text(js, encoding="utf-8")
    ng = {**ground_look.look(dict(DEFAULTS)), "cover": {"file": "x"}}
    (at / "ng.json").write_text(json.dumps(ng), encoding="utf-8")
    for name, data in {
        "big": dds(16),
        "small": dds(8),
        "other": dds(16, 99, 16),
        "cut": dds(16)[:200],
        "html": b"<!doctype html>" * 20,
        "format": dds(16, 2),
    }.items():
        (at / f"{name}.dds").write_bytes(data)
    (at / "run.mjs").write_text(RUN, encoding="utf-8")
    out = subprocess.run([node, "run.mjs"], cwd=at, capture_output=True, text=True, encoding="utf-8")
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_a_texture_is_read_with_its_mips(got):
    assert got["sizes"] == [[16, 16, 128], [8, 8, 32], [4, 4, 8], [2, 2, 8], [1, 1, 8]]


def test_what_is_not_one_is_refused(got):
    assert got["bad"] == ["no picture in it", "not a texture", "DXGI format 2"]


def test_the_array_is_of_the_commonest_compression_from_the_size_all_have(got):
    assert got["array"] == ["BC1", ["big", "small"], [[8, 8], [4, 4], [2, 2], [1, 1]]]
    assert got["none"] == []


def test_one_of_another_shape_or_size_does_not_make_the_others_small(got):
    assert got["odd"] == [["a", "b"], 12, 2048]
    assert got["half"] == [["a", "b", "c"], 11, 1024]


def test_bc1_is_decoded_for_a_graphics_card_that_does_not_read_it(got):
    assert got["rgba"] == [255, 0, 0, 255, 0, 0, 255, 255, 170, 0, 85, 255, 85, 0, 170, 255]
    assert got["tiny"] == [255, 0, 0, 255]


def test_each_surface_code_is_drawn_as_the_plain_colours_have_it(got):
    look = ground_look.look(dict(DEFAULTS))
    own = look["textures"]["linings"]
    assert got["codes"] == {c: c if c in own else look["code_classes"].get(c, "flat") for c in look["codes"]}
    assert got["unknown"] == "grass"


def test_the_land_cover_maps_textures_are_asked_for_with_a_map_only(got):
    with_map, without, with_concrete = got["wanted"]
    assert with_map > without > 0
    assert with_concrete == without + 1  # a lining's when the stage has it
