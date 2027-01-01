"""The 3D view's light (gui/web/light3d.js): where the sun is by the hour, and what the weather leaves of it."""

import json
import math
import os
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).resolve().parents[1] / "src" / "acr_map_generator" / "gui" / "web"

RUN = """
import * as THREE from "THREE_URL";
import { WEATHERS, clockAt, light, moonAt, sunAt } from "./light3d.mjs";
const renderer = { shadowMap: {} }, scene = new THREE.Scene(), camera = new THREE.PerspectiveCamera();
const l = light(scene, renderer), sun = scene.children.find((o) => o.isDirectionalLight);
const NOON = sunAt(172, 14, { lat: 47, lon: 2 }, 2);
const AT = { lat: 47.75, lon: 2.36 }, MOON = moonAt(172, 14, AT, 2, 2026);
const moons = [[3, 11], [18, 21]].map(([d, h]) => moonAt(d, h, AT, 1, 2026).dot(sunAt(d, h, AT, 1)));
const seen = {};
for (const [name, moon] of [["full", 1], ["new", -1]]) {
  const under = sunAt(172, 1, AT, 2), up = new THREE.Vector3(-under.x, -under.y, -under.z);
  l.set(under, moon > 0 ? up : under, "clear");
  seen[name] = [sun.intensity, 0, l.cast(camera, 0, name, true), sun.castShadow];
}

for (const w of [...Object.keys(WEATHERS), "never heard of"]) {
  l.set(NOON, MOON, w);
  renderer.shadowMap.needsUpdate = false;
  seen[w] = [sun.intensity, scene.fog.density, l.cast(camera, 0, "a", true), sun.castShadow, !!renderer.shadowMap.needsUpdate];
}
l.set(NOON, MOON, "clear");
const cast = (y, what, on = true) => {
  camera.position.y = y;
  renderer.shadowMap.needsUpdate = false;
  return [l.cast(camera, 0, what, on), renderer.shadowMap.needsUpdate, Math.round(sun.shadow.camera.right)];
};
const casts = [cast(1.5, "a"), cast(1.6, "a"), cast(1.6, "b")];
await new Promise((r) => setTimeout(r, 200));
casts.push(cast(1.6, "b"), cast(1.6, "b", false), cast(1000, "b"));
console.log(JSON.stringify({ sun: [2, 7, 13.9, 20, 23.5].map((h) => sunAt(172, h, { lat: 47.75, lon: 2.36 }, 2).toArray()),
  winter: sunAt(355, 12.8, { lat: 47.75, lon: 2.36 }, 1).toArray(), south: sunAt(355, 12, { lat: -37, lon: 145 }, 10).toArray(),
  moons, west: [clockAt(-8.4, 172, 12), clockAt(-8.4, 10, 12), clockAt(-40, 172, 12)],
  haze: (l.set(NOON, MOON, "fog"), [0, 100, 1200].map((m) => (l.through(m), scene.fog.density))),
  clock: [clockAt(145, 172, 12), clockAt(2, 172, 12), clockAt(2, 10, 12)], seen, casts }));
"""


@pytest.fixture(scope="module")
def got(tmp_path_factory):
    node = shutil.which("node")
    if not node:
        pytest.skip("needs Node.js")
    at = tmp_path_factory.mktemp("js")
    three = (WEB / "vendor" / "three" / "three.module.min.js").as_uri()
    js = (WEB / "light3d.js").read_text(encoding="utf-8").replace('from "three"', f'from "{three}"')
    (at / "light3d.mjs").write_text(js, encoding="utf-8")
    (at / "run.mjs").write_text(RUN.replace("THREE_URL", three), encoding="utf-8")
    out = subprocess.run(
        [node, "run.mjs"],
        cwd=at,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env={**os.environ, "TZ": "Europe/Paris"},
    )
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_the_sun_goes_from_east_to_west_by_the_south(got):
    night, morning, noon, evening, late = got["sun"]
    assert morning[0] > 0.8 and evening[0] < -0.8  # x: the east
    assert morning[1] > 0 and evening[1] > 0 and night[1] < 0 and late[1] < 0


def test_the_sun_is_as_high_as_the_day_and_the_place_have_it(got):
    def height(at):
        return math.degrees(math.asin(at[1]))

    assert height(got["sun"][2]) == pytest.approx(90 - 47.75 + 23.44, abs=0.3) and got["sun"][2][2] > 0
    assert height(got["winter"]) == pytest.approx(90 - 47.75 - 23.44, abs=0.3)
    assert height(got["south"]) == pytest.approx(90 - 37 + 23.44, abs=1) and got["south"][2] < 0  # by the north there


def test_the_moon_is_across_from_the_sun_when_full_and_beside_it_when_new(got):
    full, new = got["moons"]  # 3 January 2026, 10:03 UTC; 18 January 2026, 19:52 UTC
    assert full < -0.98 and new > 0.98


def test_the_stage_is_seen_from_high_above_in_the_fog(got):
    drive, near, far = got["haze"]
    assert drive == near > 4 * far > 0


def test_the_clocks_are_the_places(got):
    assert got["west"] == [2, 1, -3]  # in Spain all year, on a computer in Paris
    assert got["clock"] == [10, 2, 1]


def test_the_weather_takes_the_sun_and_its_shadows(got):
    seen = got["seen"]
    assert seen["clear"][0] > seen["clouds"][0] > seen["overcast"][0] > seen["fog"][0] > 0
    assert seen["fog"][1] > 10 * seen["overcast"][1]
    assert [seen[w][3:] for w in ("clear", "clouds", "overcast", "fog")] == [[True, True]] * 2 + [[False, False]] * 2
    assert 0 < seen["full"][0] < seen["clear"][0] / 4 and seen["full"][3]  # the moon's
    assert seen["new"][0] == 0 and not seen["new"][3]
    assert seen["never heard of"] == seen["clear"]


def test_the_shadows_are_cast_again_only_when_something_changed(got):
    first, same, soon, later, off, high = got["casts"]
    assert first == [True, True, 130] and same == [True, False, 130]
    assert soon[:2] == [False, False] and later[:2] == [True, True]  # not at every picture while it moves
    assert off[:2] == [True, False]
    assert high[1] and high[2] > 1000  # from high up, over more ground
