"""What the About window shows, in gui/web/: licences.json, the software and fonts of the Windows app with their licence
texts, read from the installed packages, the vendored folders and THIRD_PARTY_NOTICES.md; and TERMS.md, a copy of the
root's. Run it again when one of them changes (tests/test_about.py tells), on Windows:

uv run --extra gui python scripts/make_licences.py"""

from __future__ import annotations

import json
import sys
from importlib.metadata import distribution
from pathlib import Path

from packaging.requirements import Requirement

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src" / "acr_map_generator" / "gui" / "web"
VENDOR = WEB / "vendor"
WORDS = ("licen", "copying", "notice")
RULE = "\n\n" + "-" * 72 + "\n\n"
OURS = ("LICENSE-MIT", "LICENSE-APACHE", "THIRD_PARTY_NOTICES.md")
# (name, licence, address, folder, its files)
OTHERS = (
    ("ACR Map Generator", "MIT OR Apache-2.0", "https://github.com/icq4ever/ACRMapGenerator", ROOT, OURS),
    (
        "ACR Extra Stages (the builder)",
        "MIT OR Apache-2.0",
        "https://github.com/cherrymcgerry/acr-extrastages",
        ROOT / "builder",
        OURS,
    ),
    ("Leaflet", "BSD-2-Clause", "https://leafletjs.com", VENDOR / "leaflet", ("LICENSE",)),
    ("three.js", "MIT", "https://threejs.org", VENDOR / "three", ("LICENSE",)),
    ("i18next", "MIT", "https://www.i18next.com", VENDOR / "i18next", ("LICENSE",)),
    ("Inter", "OFL-1.1", "https://rsms.me/inter/", VENDOR / "inter", ("LICENSE.txt",)),
    ("Barlow", "OFL-1.1", "https://github.com/jpt/barlow", VENDOR / "barlow", ("LICENSE.txt",)),
    ("JetBrains Mono", "OFL-1.1", "https://www.jetbrains.com/lp/mono/", VENDOR / "jetbrains-mono", ("LICENSE.txt",)),
    (
        "Twemoji Country Flags",
        "MIT, CC-BY-4.0 (the flags)",
        "https://github.com/talkjs/country-flag-emoji-polyfill",
        VENDOR / "twemoji-flags",
        ("LICENSE.md",),
    ),
    ("Python", "PSF-2.0", "https://www.python.org", Path(sys.base_prefix), ("LICENSE.txt",)),
)
# where a package's metadata has the whole text, or nothing, in place of the licence's name
NAMED = {
    "clr-loader": "MIT",
    "cycler": "BSD-3-Clause",
    "kiwisolver": "BSD-3-Clause",
    "matplotlib": "Matplotlib License (PSF-based)",
    "pywebview": "BSD-3-Clause",
    "scipy": "BSD-3-Clause",
}


def packages() -> dict:
    """{name: distribution} of all the app needs at run time on this PC, those of its packages included."""
    seen, out = set(), {}

    def go(name: str, extras: tuple[str, ...]) -> None:
        d = distribution(name)
        key = d.metadata["Name"].lower().replace("_", "-")
        if (key, extras) in seen:
            return
        seen.add((key, extras))
        out[key] = d
        for r in map(Requirement, d.requires or []):
            if r.marker is None or any(r.marker.evaluate({"extra": e}) for e in extras or ("",)):
                go(r.name, tuple(sorted(r.extras)))

    go("acr-map-generator", ("gui",))
    return {k: out[k] for k in sorted(out) if k != "acr-map-generator"}


def _address(d) -> str:
    urls = dict(u.split(", ", 1) for u in d.metadata.get_all("Project-URL") or [] if ", " in u)
    urls = {k.lower(): u for k, u in urls.items()}
    for k in ("homepage", "home", "source", "source code", "repository", "github", "documentation"):
        if urls.get(k, "").startswith("https://"):
            return urls[k]
    return f"https://pypi.org/project/{d.metadata['Name']}/"


def _text(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n").strip()


def _package(key: str, d) -> dict:
    m = d.metadata
    licence = NAMED.get(key) or m.get("License-Expression") or m.get("License") or ""
    if not licence or "\n" in licence or len(licence) > 80:
        raise SystemExit(f"{key}: name its licence in NAMED")
    texts = {}
    for f in d.files or []:
        if any(w in f.name.lower() for w in WORDS) and f.suffix.lower() not in (".py", ".pyc", ".pyi"):
            at = Path(f.locate())
            if at.is_file():
                texts[_text(at)] = None
    return {"name": m["Name"], "licence": licence, "url": _address(d), "text": RULE.join(texts)}


def others() -> list[dict]:
    return [
        {"name": name, "licence": licence, "url": url, "text": RULE.join(_text(folder / f) for f in files)}
        for name, licence, url, folder, files in OTHERS
    ]


if __name__ == "__main__":
    all_ = others() + [_package(k, d) for k, d in packages().items()]
    to = WEB / "licences.json"
    to.write_text(json.dumps(all_, ensure_ascii=False, indent=0) + "\n", encoding="utf-8", newline="\n")
    (WEB / "TERMS.md").write_text(_text(ROOT / "TERMS.md") + "\n", encoding="utf-8", newline="\n")
    without = [x["name"] for x in all_ if not x["text"]]
    print(f"{len(all_)} in {to.name}, {to.stat().st_size / 1024:.0f} KB; without a text: {without}")
