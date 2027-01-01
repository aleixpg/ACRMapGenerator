"""The weather in the game: which of the game's regions a location's stages draw their weather from (the builder's
spec Weather, acr-additive Weather.cs). Without one, a stage has its template's, Wales': rain almost half the time
and clear skies hardly ever, whatever the place.

The choice is the project's, saved as [location] weather in its file: "auto" (the default) or a region. Auto goes by
the place's climate, as the scenery's palette does (export.scenery.COUNTRY_PALETTE), for a summer's day as the sky
is: Greece by the Mediterranean, Alsace in temperate Europe (Wales in Britain and Ireland), Sweden up north. A country
the palettes do not list goes by its latitude (LATITUDE_REGION).
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

AUTO = "auto"

# The game's regions as its tables have them (game 1.0, Data/Database/Main/Common/DT_WeatherTypesDistributions and
# Data/Weather/Temperatures/Ranges/<region>/*Clear*): how often each kind of weather comes up (%, the weather types'
# weights grouped: clouds light and heavy, rain light, heavy and storm, fog light and heavy, snow light, heavy and
# blizzard) and the midday air under a clear sky (°C, lowest to highest).
REGIONS: dict[str, dict] = {
    "Wales": {"name": "Wales", "clear": 4.3, "clouds": 21.3, "rain": 42.6, "fog": 17.0, "snow": 14.9, "temp": (5, 18)},
    "Greece": {"name": "Greece", "clear": 30.0, "clouds": 30.0, "rain": 35.0, "fog": 5.0, "snow": 0.0, "temp": (20, 40)},
    "Alsace": {"name": "Alsace", "clear": 29.0, "clouds": 29.0, "rain": 33.8, "fog": 4.8, "snow": 3.4, "temp": (15, 25)},
    "MonteCarlo": {"name": "Monte Carlo", "clear": 24.4, "clouds": 19.5, "rain": 9.8, "fog": 12.2, "snow": 34.1,
                   "temp": (-5, 25)},
    "Sweden": {"name": "Sweden", "clear": 25.0, "clouds": 20.0, "rain": 4.5, "fog": 5.5, "snow": 45.0, "temp": (-10, 5)},
    "Livigno": {"name": "Livigno", "clear": 25.0, "clouds": 20.0, "rain": 10.0, "fog": 12.5, "snow": 32.5,
                "temp": (-5, 15)},
}  # fmt: skip
TEMPLATE = "Wales"  # what a stage has without a region: its template's (gen-ir-spec.ps1's Hafren South)
PALETTE_REGION = {"mediterranean": "Greece", "temperate": "Alsace", "boreal": "Sweden"}
# nearer than the palette's; La Réunion is green, but warm and without snow
COUNTRY_REGION = {"GB": "Wales", "IE": "Wales", "RE": "Greece"}
# a country not listed: from this latitude on (°, north or south), the first that holds. The limits lie between the listed
# countries: Estonia is north of 57.5°, Germany between 47° and 55°, Greece south of 42°
LATITUDE_REGION = ((57.0, "Sweden"), (45.0, "Alsace"), (0.0, "Greece"))


def country_regions() -> dict[str, str]:
    """The region of each country auto knows: its own (COUNTRY_REGION), else its palette's."""
    from .export.scenery import COUNTRY_PALETTE

    return {**{c: PALETTE_REGION[p] for c, p in COUNTRY_PALETTE.items()}, **COUNTRY_REGION}


def auto_region(country: str | None, lat: float | None = None) -> str:
    """The region "auto" picks: the country's (country_regions), else the latitude's; Greece with neither."""
    known = country_regions().get((country or "").upper())
    if known:
        return known
    return next(r for least, r in LATITUDE_REGION if abs(lat or 0.0) >= least)


def check(choice: str) -> str:
    """A choice as kept: "auto" or one of REGIONS (its key); ValueError otherwise."""
    if choice == AUTO or choice in REGIONS:
        return choice
    raise ValueError(f"weather {choice!r}: auto or one of {', '.join(REGIONS)}")


def region(location: dict) -> str:
    """The region a location's stages get: its [location] weather, or auto's for its country and latitude ("lat")."""
    choice = location.get("weather") or AUTO
    return auto_region(location.get("country"), location.get("lat")) if choice == AUTO else check(choice)


def of_project(project: Path, location: dict) -> dict:
    """The location with its "lat" where auto needs it: the latitude the project's first stage starts at, from its
    files (the app's own is Session.latitude), so that an export and an install get the same region."""
    choice, country = location.get("weather") or AUTO, (location.get("country") or "").upper()
    if choice != AUTO or country in country_regions() or location.get("lat") is not None:
        return location
    from .core.stage import project_route_file
    from .core.trace import read_trace, stage_entries

    route = project_route_file(project)
    lines = [e.line.coords for e in stage_entries(read_trace(route))] if route.is_file() else []
    return location | {"lat": next((round(c[0][1], 4) for c in lines if c), None)}


def info(location: dict) -> dict:
    """For the app: the choice, the region it gives, auto's and every region's figures. A choice the app does not
    know (the project file edited by hand) is shown as auto's region, with the error; Install refuses it."""
    choice = location.get("weather") or AUTO
    try:
        got, error = region(location), None
    except ValueError as e:
        got, error = auto_region(location.get("country"), location.get("lat")), str(e)
    return {
        "choice": choice,
        "region": got,
        "error": error,
        "auto": auto_region(location.get("country"), location.get("lat")),
        "auto_by": {  # why, for its card: the country (known: listed), the latitude, and the rule itself
            "country": (location.get("country") or "").upper(),
            "known": (location.get("country") or "").upper() in country_regions(),
            "lat": location.get("lat"),
            "countries": country_regions(),
            "latitudes": LATITUDE_REGION,
        },
        "template": TEMPLATE,
        "regions": REGIONS,
    }


def read(project: Path) -> str:
    """The project file's [location] weather ("auto" without one)."""
    from .core.stage import location_file

    path = location_file(project)
    if not path.is_file():
        return AUTO
    loc = tomllib.loads(path.read_text(encoding="utf-8")).get("location") or {}
    return str(loc.get("weather") or AUTO)


def write(project: Path, choice: str) -> bool:
    """Keep the choice in the project file's [location] (auto: the key goes); True when the file changed."""
    from .core.stage import location_file

    choice = check(choice)
    path = location_file(project)
    if not path.is_file():
        raise FileNotFoundError(f"{path}: no project file: save the project first")
    text = path.read_text(encoding="utf-8")
    head, sep, rest = text.partition("[location]\n")
    if not sep:
        raise ValueError(f"{path}: no [location] table")
    end = re.search(r"(?m)^\[", rest)  # the next table
    body, tail = (rest[: end.start()], rest[end.start() :]) if end else (rest, "")
    body = re.sub(r"(?m)^weather = .*\n", "", body)
    if choice != AUTO:
        line = f'weather = "{choice}"  # the game region whose weather the stages draw from (default: auto)\n'
        body = re.sub(r"(?m)^(country = .*\n)", lambda m: m.group(1) + line, body, count=1)
        if line not in body:
            body = body.rstrip("\n") + "\n" + line + ("\n" if tail else "")
    new = head + sep + body + tail
    if new == text:
        return False
    path.write_text(new, encoding="utf-8", newline="\n")
    return True
