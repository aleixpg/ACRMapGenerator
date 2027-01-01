"""The page's distances along a stage (gui/web/along.js): from the start line, the way it is driven, in one place."""

import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

WEB = Path(__file__).parent.parent / "src" / "acr_map_generator" / "gui" / "web"

RUN = """
const spans = new Map();
const variants = { span: (line) => spans.get(line) || null };
const kmAlong = () => [0, 0.5, 1];
%s
const built = { m: [0, 1000], start_m: 93.4 };
const back = { m: [0, 1000], start_m: 93.4 };
spans.set(back, { back: true, marks: [[800, "start", "S"]] });
const p = { route: [[0, 0], [1, 1], [2, 2]], marks: [{ timing: "start", km: 0.1 }] };
const first = along.routeText(p, 0);
p.marks = [];  // the start's placemark taken out: from the line's first point
console.log(JSON.stringify([
  along.text(built, 93.4), along.text(built, 92), along.text(built, 0), along.ends(built, 1093.4, 593.4),
  along.ends(back, 300, 700), along.text({ start_m: 40 }, 1040), first, along.routeNum(p, 0.5),
]));
"""


def test_distances_count_from_the_start_line():
    node = shutil.which("node")
    if node is None:
        pytest.skip("no Node.js to run the page's code in")
    code = RUN % (WEB / "along.js").read_text(encoding="utf-8")
    out = subprocess.run([node, "-"], input=code, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == [
        "0.00 km",
        "0.00 km",  # not -0.00
        "-0.09 km",  # the run-up
        ["0.50 km", "1.00 km"],
        ["0.10 km", "0.50 km"],  # driven the other way: the far end first
        "1.00 km",
        "-0.10 km",
        "0.50",
    ]


def test_no_step_writes_a_distance_along_the_stage_itself():
    """A place's metres (from_m, at_m...) are written by along.js, or they count from the line's first point again."""
    own = re.compile(r"(?:km\(|\(\()?[\w.]*\b(?:from|to|at)_m / 1000\)")
    found = [
        f"{f.name}: {line.strip()}"
        for f in WEB.glob("*.js")
        if f.name != "along.js"
        for line in f.read_text(encoding="utf-8").splitlines()
        if own.search(line)
    ]
    assert found == []
