"""Nothing written in a name runs in the page, which can ask the app to read and write files."""

import base64
import hashlib
import re

import pytest
from browser_page import WEB, use

from acr_map_generator.core.files import beside

BAD = '<img src=x onerror="window.ran=1"><svg onload="window.ran=1"></svg><a href="javascript:window.ran=1">x</a>'


def test_the_maps_texts_show_a_name_as_it_is(tmp_path):
    got = use(
        tmp_path,
        f"""
const bad = {BAD!r};
await openProject("A");
const mk = L.marker([42, 9]).addTo(map).bindTooltip(`${{bad}}<br><span class="muted" onclick="window.ran=1">x</span>`).openTooltip();
const tip = mk.getTooltip().getElement();
const pop = L.popup().setLatLng([42, 9]).setContent(bad).openOn(map).getElement();
const sign = L.marker([42, 9], {{ icon: L.divIcon({{ html: `<div class="badge" style="color:red" onclick="window.ran=1">${{bad}}</div>` }}) }}).addTo(map).getElement();
const own = document.createElement("b");
const node = L.marker([42, 9]).addTo(map).bindTooltip(own).openTooltip().getTooltip().getElement();
await wait(300);
const of = (e) => [e.querySelectorAll("img, a:not(.leaflet-popup-close-button), svg, script").length, e.textContent.includes("<img src=")];
return {{ tip: of(tip), pop: of(pop), sign: of(sign), ran: window.ran || 0,
  br: tip.querySelectorAll("br").length, cls: tip.querySelector("span.muted").attributes.length,
  badge: sign.querySelector(".badge").getAttribute("style"), node: node.contains(own) }};
""",
    )
    assert got["tip"] == got["pop"] == [0, True] and got["ran"] == 0
    assert got["sign"] == [1, True]  # a sign may have a shape, its onload gone
    assert (got["br"], got["cls"], got["badge"], got["node"]) == (1, 1, "color:red", True)  # the app's own marks stay


def test_no_script_runs_that_is_not_the_apps(tmp_path):
    """Where one gets into the page all the same: the Content-Security-Policy, in the print page too."""
    got = use(
        tmp_path,
        f"""
const bad = {BAD!r};
const box = document.createElement("div");
document.body.append(box);
box.innerHTML = bad;
const html = notes.printHTML({{ start_m: 0, finish_m: 1000, calls: [], memo: bad }}, {{ location: `</style>${{bad}}`, stage: "SS1", author: bad, paper: "A4" }});
const frame = document.createElement("iframe");
frame.srcdoc = html + `<script>parent.ran = 2</scr` + `ipt>`;
document.body.append(frame);
await new Promise((done) => (frame.onload = done));
await wait(300);
return {{ ran: window.ran || 0, img: frame.contentDocument.querySelectorAll("img").length, rules: frame.contentDocument.querySelector("style").sheet.cssRules.length, styles: html.match(/<\\/style>/g).length }};
""",
    )
    assert got["ran"] == 0 and got["img"] == 0 and got["rules"] > 10 and got["styles"] == 1


def test_the_import_map_is_the_one_allowed():
    page = (WEB / "index.html").read_text(encoding="utf-8")
    text = re.search(r'<script type="importmap">(.*?)</script>', page, re.S)[1]
    want = base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode()
    assert f"'sha256-{want}'" in page, "the import map changed: put this hash into the Content-Security-Policy"


@pytest.mark.parametrize(
    "name", ["../x.tif", "/etc/x", "a/../../x", "//host/share/x", ""] + ["C:/x", r"\\\\host\\share\\x"]
)
def test_a_build_file_names_only_files_of_its_project(tmp_path, name):
    if name.startswith(("C:", "\\")) and __import__("sys").platform != "win32":
        pytest.skip("a name as any other there")
    with pytest.raises(ValueError, match="outside the project"):
        beside(tmp_path / "build", name)


def test_a_build_file_beside_its_index(tmp_path):
    assert beside(tmp_path, "a/b.tif") == tmp_path / "a/b.tif"
    assert beside(tmp_path / "s/build", "../../out/x", within=tmp_path) == tmp_path / "s/build/../../out/x"
    with pytest.raises(ValueError):
        beside(tmp_path / "s/build", "../../../x", within=tmp_path)
