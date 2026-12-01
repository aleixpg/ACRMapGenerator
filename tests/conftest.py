import shutil
from pathlib import Path

import pytest

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "fr_la_fauge"


@pytest.fixture(autouse=True)
def _own_locations(tmp_path, monkeypatch):
    """Every test works in its own locations/ and out/ (tmp_path), never in the repository's, where the user's
    stages and results are."""
    from acr_map_generator.core import area
    from acr_map_generator.core import stage as stage_mod

    monkeypatch.setattr(stage_mod, "LOCATIONS_DIR", tmp_path / "locations")
    monkeypatch.setattr(area, "OUT_DIR", tmp_path / "out")


@pytest.fixture
def example_location(tmp_path, monkeypatch):
    """A locations/ folder in tmp_path with one location, x, holding a copy of an example stage as t.toml (stage id
    x_t): make(stage="ss1") returns the location folder."""
    from acr_map_generator.core import stage as stage_mod

    locations = tmp_path / "locations"
    monkeypatch.setattr(stage_mod, "LOCATIONS_DIR", locations)

    def make(stage: str = "ss1") -> Path:
        folder = locations / "x"
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copy(EXAMPLE / "location.toml", folder / "location.toml")
        shutil.copy(EXAMPLE / f"{stage}.toml", folder / "t.toml")
        return folder

    return make
