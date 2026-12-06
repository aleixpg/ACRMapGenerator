from acr_map_generator.gui import places


def test_a_position_typed_in_needs_no_search():
    assert places.position("58.03, 26.48")["lat"] == 58.03
    p = places.position("58.03 26.48")
    assert (p["lat"], p["lon"]) == (58.03, 26.48)
    p = places.position("120.5, 45.2")  # lon first: cannot be a latitude
    assert (p["lat"], p["lon"]) == (45.2, 120.5)
    assert places.position("Otepää") is None
    assert places.position("100, 200") is None
    assert places.search("  58.03,26.48 ")[0]["kind"] == "position"


def test_a_name_is_looked_up_once_and_its_box_kept(monkeypatch):
    calls = []

    class Answer:
        def raise_for_status(self):
            pass

        def json(self):
            return [
                {
                    "display_name": "Otepää linn, Valga maakond, Eesti",
                    "lat": "58.0585",
                    "lon": "26.4961",
                    "boundingbox": ["58.04", "58.07", "26.46", "26.51"],  # south, north, west, east
                    "type": "administrative",
                }
            ]

    def get(url, params, headers, timeout):
        calls.append((params, headers))
        return Answer()

    monkeypatch.setattr(places.requests, "get", get)
    monkeypatch.setattr(places, "_cache", {})
    monkeypatch.setattr(places, "MIN_INTERVAL_S", 0)
    got = places.search("Otepää")
    assert got[0]["bbox"] == [58.04, 26.46, 58.07, 26.51]  # south, west, north, east
    assert places.search("otepää  ") == got and len(calls) == 1  # cached
    assert "acr-map-generator" in calls[0][1]["User-Agent"]
