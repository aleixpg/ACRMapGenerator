"""The page's side roads (Route): their zones stay when a road is changed."""

from browser_page import use


def test_zones_stay_when_a_side_road_changes(tmp_path):
    shown, kept = use(
        tmp_path,
        """
  const road = (name, x) => ({ name, surface: "Gravel", coords: [[x, 42], [x, 42.001]] });
  const ring = [[9, 42], [9.01, 42], [9.01, 42.01]];
  app.side.ASS1 = { roads: [road("one", 9.002), road("two", 9.004)], zones: [{ length_m: 30, coords: ring }] };
  await openProject("A"); await pickStage("SS1");
  await setSideRoadSurface(0, "Tarmac");
  const shown = state.preview.side_roads.zones.length;
  await setSideRoadSurface(1, "Tarmac");
  await pressKey("z", { ctrlKey: true }); // puts back the roads and the zones the page knew
  return [shown, app.side.ASS1.zones.length];""",
    )
    assert (shown, kept) == (1, 1)
