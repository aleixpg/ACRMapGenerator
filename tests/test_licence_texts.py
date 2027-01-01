"""Every licence a design can have is explained in the location's panel (fetch.js LICENCE_KEYS, route.json)."""

import json
import re
from pathlib import Path

from acr_map_generator import gui
from acr_map_generator.core.stage import LICENCES

WEB = Path(gui.__file__).parent / "web"


def test_every_licence_is_explained_in_every_language():
    keys = re.search(r"const LICENCE_KEYS = \{(.*?)\};", (WEB / "fetch.js").read_text(encoding="utf-8")).group(1)
    keys = dict(re.findall(r'"([^"]*)": "(\w+)"', keys))
    assert set(keys) == {*LICENCES, ""}
    for route in WEB.glob("locales/*/route.json"):
        texts = json.loads(route.read_text(encoding="utf-8"))
        for key in keys.values():
            assert texts[f"route.licence.{key}.short"] and texts[f"route.licence.{key}.text"], (route, key)
