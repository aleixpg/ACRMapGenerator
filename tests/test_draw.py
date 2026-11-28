import json

import numpy as np
from pyproj import Transformer

from acr_map_generator.process import draw

X0, Y0 = 700000.0, 6400000.0
TO_LL = Transformer.from_crs("EPSG:2154", "EPSG:4326", always_xy=True)


def _ladder_features():
    """Two parallel roads y = 0 and y = 100 joined at x = 0 and x = 1000 (Lambert-93 around X0, Y0)."""
    xs = np.arange(0, 1001, 50.0)

    def way(coords, **props):
        return {"type": "Feature", "properties": props, "geometry": {"type": "LineString", "coordinates": coords}}

    return [
        way([[X0 + x, Y0] for x in xs], highway="secondary"),
        way([[X0 + x, Y0 + 100] for x in xs], highway="track"),
        way([[X0, Y0], [X0, Y0 + 100]], highway="track"),
        way([[X0 + 1000, Y0], [X0 + 1000, Y0 + 100]], highway="track"),
    ]


def _ll(x, y):
    return list(TO_LL.transform(X0 + x, Y0 + y))


def test_legs_follow_the_roads(monkeypatch):
    monkeypatch.setattr(draw, "_cached_roads", lambda provider, area, log: _ladder_features())
    d = draw.Drawer("drawtest", log=lambda *a: None)
    first = d.snap(_ll(3, 4))
    assert first["on_road"] and np.allclose(first["coords"][0], _ll(0, 0), atol=1e-7)
    leg = d.leg(_ll(0, 0), _ll(1000, 104))  # to the far end of the upper road: up at x=0 or x=1000
    assert leg["on_roads"] and len(leg["coords"]) > 3
    assert np.allclose(leg["coords"][-1], _ll(1000, 100), atol=1e-7)
    straight = d.leg(_ll(0, 0), _ll(500, 600))  # 500 m from any road: straight
    assert not straight["on_roads"] and len(straight["coords"]) == 2
    assert not d.leg(_ll(0, 0), _ll(1000, 0), follow_roads=False)["on_roads"]
    json.dumps(leg)  # plain data for the page
