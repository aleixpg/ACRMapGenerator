"""Pacenotes from the road geometry, in the Stage IR `pacenotes.tokens` format.

The builder (acr-extrastages, `stage-build --pacenote-map`) maps each token to an ACR pacenote row. It places the
corner's row and length from the built road itself, so a token only needs its kind, direction, severity and the
point where a co-driver would read it (`gate_distance`, on the IR's gate-distance scale).

Method:
- **Smoothing**: the LiDAR centreline is smoothed with a Gaussian of SMOOTH_M first. Its ±0.2 m lateral jitter otherwise
  shows up as extra "corners" (SS8 section: 155 corners raw, 97 at 8 m, 84 at 12 m, where short S-bends start to merge).
  The calibration below was made on a smooth driving spline, so this brings the input closer to it.
- **Corners**: on a 2 m resampling of the centreline, runs whose radius over a ±5 m window is below MAX_RADIUS, with
  the same turn direction, merged across gaps under 10 m, and kept when they turn at least MIN_TURN. Direction comes
  from the heading change in plan (counter-clockwise from above = left).
- **Calibration**: against the stock calls of the four Assetto Corsa Rally tarmac stages (Bollène, Sisteron, Munster,
  Saverne), both directions: 966 graded corners and 58 hairpins on each stage's driving spline, with the same
  smoothing and window as here (`scripts/pacenote_calibration.py`).
- **Severity**: score = sqrt(turn in degrees) / minimum radius in m, cut at SCORE_CUTS (fitted on the stock call
  spans: 58 % exact, 95 % within one step; leave-one-stage-out 53 % / 95 %). Hairpin: turn ≥ 125° and radius < 20 m;
  the smoothing widens hairpins to 10–15 m, so a tighter radius test misses them. No automatic "square": stock tables
  have 2 in 1000 corners and a radius/angle rule only produced false ones.
- **End to end** (this detector and severity on the stock splines, against the calls): 84 % of the called corners
  found at 96 % precision; grade 46 % exact, 89 % within one step, bias −0.25 step (a detected run can span two
  called corners and takes the tighter radius); 56 of 58 hairpins. The previous rule (radius 140 m, 20°, cuts from one
  stage, hairpin < 8 m): 67 % found, 32 % / 75 %, bias −0.62, 3 of 58 hairpins. Missed corners are mostly 5s and 6s
  turning under 12°. SS8: about 11 corners/km (Monte Carlo stock stages: 11-13/km).
- **Calls**: corners less than LINK m apart form one call (the builder says "into" / "and"), with at most MAX_LINKED
  corners and none starting more than CALL_REACH m past the read point: the builder walks a call's corners along the
  road, so long chains drift onto the wrong bends. A straight of 40 m or
  more after a call is added as a distance subcall. All subcalls of a call share the read point, LEAD m before its
  first corner. A finish token is read 50 m before the finish line.
- **Hairpin kinds, as candidates** (the same stock tables, 58 hairpin rows): an open hairpin is wider (min radius
  13-18 m, median 15) than a hairpin (9-15, median 10), an acute one tighter (7-8, 3 rows only). A hairpin found with
  a radius of OPEN_HP_RADIUS m or more is offered as an open hairpin: 10 of 11 open hairpins come out right, but so do
  8 of 41 plain ones, so it is a suggestion on the call, not its grade. Acute ones are not offered: 3 rows are too few,
  and the La Fauge lines measure most hairpins under 7.5 m (4 of 5 on SS1 would have been "acute"). Kinks
  and flats (turns of 1-12°, radii 80-430 m) overlap the 6s and mostly turn less than MIN_TURN: not told apart.
"""

from __future__ import annotations

import math

import numpy as np

STEP_M = 2.0  # resampling
SMOOTH_M = 8.0  # Gaussian sigma (m along the road) applied to the centreline before measuring curvature
WINDOW_M = 5.0  # curvature window (± m)
MAX_RADIUS = 200.0  # corners: radius below this (140 m left no room for 5s and 6s)
MIN_TURN = 12.0  # degrees: the stock tables call bends down to ~10°; smaller turns are mostly residue
MERGE_GAP = 10.0  # m between same-direction runs to merge
SCORE_CUTS = [(0.716, "1"), (0.208, "2"), (0.091, "3"), (0.036, "4"), (0.017, "5")]  # else "6"
HAIRPIN_TURN = 125.0  # degrees
HAIRPIN_RADIUS = 20.0  # m, on the smoothed line
OPEN_HP_RADIUS = 13.0  # m: a hairpin this wide or wider may be an open hairpin (a suggestion)
LEAD = 90.0  # m: read point before a call's first corner
LINK = 40.0  # m: corners closer than this form one call
MAX_LINKED = 4  # corners per call at most
CALL_REACH = 150.0  # m: a call ends before a corner that starts further than this past its read point
MIN_DISTANCE_CALL = 40.0  # m: shorter straights are not called
FINISH_LEAD = 50.0  # m
EDIT_SNAP = 15.0  # m: a hand edit applies to the corner whose span is within this of its point (along the road)
ADDED_HALF = 10.0  # m: an added call's corner spans this either side of its point
WORDS_HALF = 4.0  # m: an added call of words alone (no corner) spans this either side of its point


def _smooth(a: np.ndarray, sigma: float) -> np.ndarray:
    """Gaussian smoothing along axis 0 (sigma in samples), edge-padded so the ends stay put."""
    if sigma <= 0:
        return a
    r = int(np.ceil(3 * sigma))
    k = np.exp(-0.5 * (np.arange(-r, r + 1) / sigma) ** 2)
    k /= k.sum()
    pad = np.pad(a, [(r, r), (0, 0)], mode="edge")
    return np.column_stack([np.convolve(pad[:, j], k, mode="valid") for j in range(a.shape[1])])


def severity(turn_deg: float, min_radius: float) -> str:
    turn = abs(turn_deg)
    if turn >= HAIRPIN_TURN and min_radius < HAIRPIN_RADIUS:
        return "hairpin"
    score = math.sqrt(turn) / max(min_radius, 1.0)
    return next((v for cut, v in SCORE_CUTS if score >= cut), "6")


def hairpin_kind(turn_deg: float, min_radius: float) -> str | None:
    """For a hairpin: "open_hairpin" when its radius says it may be one (a suggestion), else None."""
    if severity(turn_deg, min_radius) == "hairpin" and min_radius >= OPEN_HP_RADIUS:
        return "open_hairpin"
    return None


def find_corners(plan: np.ndarray, s: np.ndarray, i0: int, i1: int) -> list[tuple[int, int, float, float]]:
    """plan: (n, 2) east/north points every STEP_M; s: distances. -> [(i_start, i_end, turn_deg, min_radius_m)]"""
    head = np.unwrap(np.arctan2(np.gradient(plan[:, 1]), np.gradient(plan[:, 0])))
    a = np.clip(np.searchsorted(s, s - WINDOW_M), 0, len(s) - 1)
    b = np.clip(np.searchsorted(s, s + WINDOW_M), 0, len(s) - 1)
    span = s[b] - s[a]
    k = np.where(span > 1, (head[b] - head[a]) / np.maximum(span, 1e-9), 0.0)  # curvature, + = left
    radius = np.where(np.abs(k) > 1e-6, 1 / np.maximum(np.abs(k), 1e-9), 1e9)
    curvy = radius < MAX_RADIUS

    runs, i = [], i0
    while i <= i1:
        if not curvy[i]:
            i += 1
            continue
        j, sign = i, np.sign(k[i])
        while j + 1 <= i1 and curvy[j + 1] and np.sign(k[j + 1]) == sign:
            j += 1
        runs.append([i, j, sign])
        i = j + 1
    merged: list[list] = []
    for r in runs:
        if merged and merged[-1][2] == r[2] and s[r[0]] - s[merged[-1][1]] < MERGE_GAP:
            merged[-1][1] = r[1]
        else:
            merged.append(r)
    out = []
    for i, j, _ in merged:
        turn = math.degrees(head[j] - head[i]) if j > i else math.degrees(k[i] * 10)
        if abs(turn) >= MIN_TURN:
            out.append((i, j, turn, float(radius[i : j + 1].min())))
    return out


GUESS_HALF = 20.0  # m either side of a point: the bend that guesses a new call's direction and grade


def guess_corner(plan: np.ndarray, s: np.ndarray, xy: tuple[float, float]) -> dict:
    """The bend of the road at a point (a call added by hand): direction from the heading change over GUESS_HALF m
    either side, grade as the detection would give it (severity()), the turn and the tightest radius there."""
    t = np.arange(0.0, s[-1] + 1e-6, STEP_M)
    p = _smooth(np.column_stack([np.interp(t, s, plan[:, 0]), np.interp(t, s, plan[:, 1])]), SMOOTH_M / STEP_M)
    k = int(np.argmin(np.hypot(p[:, 0] - xy[0], p[:, 1] - xy[1])))
    h = int(round(GUESS_HALF / STEP_M))
    a, b = max(k - h, 1), min(k + h, len(t) - 2)
    head = np.unwrap(np.arctan2(np.gradient(p[:, 1]), np.gradient(p[:, 0])))
    turn = float(np.degrees(head[b] - head[a]))
    w = max(1, int(round(WINDOW_M / STEP_M)))
    radii = [
        (t[min(i + w, len(t) - 1)] - t[max(i - w, 0)])
        / max(abs(head[min(i + w, len(t) - 1)] - head[max(i - w, 0)]), 1e-6)
        for i in range(a, b + 1)
    ]
    rmin = float(min(radii)) if radii else 1e6
    return {
        "direction": "left" if turn > 0 else "right",
        "severity": severity(turn, rmin),
        "angle": int(round(abs(turn))),
        "min_radius_m": round(min(rmin, 9999.0), 1),
    }


def apply_edits(corners: list, t: np.ndarray, p: np.ndarray, edits: list[dict]) -> list:
    """Hand edits (dicts with "xy" in the plan's frame, and severity / direction / cut / plus_minus / delete) on the detected
    corners: each goes to the detected corner whose span [start, end] along the road is nearest its point (within
    EDIT_SNAP; on a tie, the one whose middle is nearest). A call added by hand is its own edit (the app changes it by
    its index), so the others never land on it: a removal next to one would take it instead of the found corner, which
    stays. An edit on a corner already removed stays there (it does not move on to the next one).
    Returns [(i, j, turn, rmin, edit or None)], deleted corners left out."""
    out = [(*c, None) for c in corners]
    found = len(out)  # the detected corners; added ones come after
    for e in edits:
        x, y = e["xy"]
        k = int(np.argmin(np.hypot(p[:, 0] - x, p[:, 1] - y)))
        se = t[k]
        if e.get("add"):  # a corner the detection missed, ADDED_HALF m either side of the point
            h = int(round((ADDED_HALF if e.get("severity") else WORDS_HALF) / STEP_M))
            turn = 1.0 if e.get("direction") == "left" else -1.0
            out.append((max(k - h, 0), min(k + h, len(t) - 1), turn, 0.0, e))
            continue
        best, bd = None, (EDIT_SNAP, np.inf)
        for n, (i, j, *_rest) in enumerate(out[:found]):
            d = (0.0 if t[i] <= se <= t[j] else min(abs(se - t[i]), abs(se - t[j])), abs(se - (t[i] + t[j]) / 2))
            if d <= bd:
                best, bd = n, d
        if best is not None and not (out[best][4] or {}).get("delete"):
            i, j, turn, rmin, _ = out[best]
            out[best] = (i, j, turn, rmin, e)
    return sorted((c for c in out if not (c[4] and c[4].get("delete"))), key=lambda c: c[0])


def make_pacenotes(
    plan: np.ndarray, s: np.ndarray, start_m: float, finish_m: float, gate_origin_m: float, edits: list | None = None
) -> dict:
    """plan: (n, 2) centreline east/north; s: its distances (m along the stage).
    start_m / finish_m: the start and finish lines (m along the stage); gate_origin_m: the stage distance of gate 0,
    so that gate_distance = stage distance − gate_origin_m. edits: hand changes, see apply_edits. Returns the IR
    `pacenotes` object."""
    t = np.arange(0.0, s[-1] + 1e-6, STEP_M)
    p = _smooth(np.column_stack([np.interp(t, s, plan[:, 0]), np.interp(t, s, plan[:, 1])]), SMOOTH_M / STEP_M)
    i0 = int(np.searchsorted(t, start_m))
    i1 = int(np.searchsorted(t, finish_m, side="right") - 1)
    corners = apply_edits(find_corners(p, t, i0, i1), t, p, edits or [])

    groups: list[list] = []
    # The builder places a call's corners by walking the road from the read point, so long chains drift: one missed
    # or extra bend shifts every later subcall. Keep calls short and within reach of their read point.
    for c in corners:
        g = groups[-1] if groups else None
        asked = ((g[-1][4] or {}).get("link_next")) if g else None  # chosen by hand on the corner before
        if g and asked in ("into", "and") and len(g) < MAX_LINKED:
            groups[-1].append(c)
        elif (
            g
            and asked != "none"
            and t[c[0]] - t[g[-1][1]] < LINK
            and len(g) < MAX_LINKED
            and t[c[0]] - (t[g[0][0]] - LEAD) <= CALL_REACH
        ):
            groups[-1].append(c)
        else:
            groups.append([c])

    def gate(d: float) -> float:
        return round(float(d - gate_origin_m), 2)

    tokens = []
    for gi, g in enumerate(groups):
        read = max(t[g[0][0]] - LEAD, start_m)
        base = {
            "call": gi + 1,
            "gate_distance": gate(read),
            "distance_m": round(float(read - start_m), 1),
            "modifiers": [],
        }
        sub = 0
        before: dict = {}
        for i, j, turn, rmin, ed in g:
            sub += 1
            ed = ed or {}
            asked_link = before.get("link_next") if sub > 1 else None
            before = ed
            if ed.get("add") and not ed.get("severity"):
                # words alone, no corner ("caution, jump"; "and keep middle"): a "note" token at its place
                tokens.append(
                    {
                        **base,
                        "subcall": sub,
                        "kind": "note",
                        **_words(ed.get("extras") or [], ed.get("pre") or []),
                        **({"link": asked_link} if asked_link in ("into", "and") else {}),
                        "edited": True,
                        **({"edit_index": ed["index"]} if "index" in ed else {}),
                        "added": True,
                        "corner_start_m": round(float(t[i] - start_m), 1),
                        "corner_end_m": round(float(t[j] - start_m), 1),
                        "corner_start_gate": gate(t[i]),
                        "corner_end_gate": gate(t[j]),
                    }
                )
                continue
            tokens.append(
                {
                    **base,
                    "subcall": sub,
                    "kind": "corner",
                    "direction": ed.get("direction") or ("left" if turn > 0 else "right"),
                    "severity": ed.get("severity") or severity(turn, rmin),
                    # a hairpin that may be an open / acute one: offered in the app, not the grade
                    **(
                        {"suggest": k}
                        if not ed.get("severity") and not ed.get("add") and (k := hairpin_kind(turn, rmin))
                        else {}
                    ),
                    # after the corner, in the game's order: plus / minus, its length, how it changes, the cut
                    "modifiers": _modifiers(ed),
                    # the words: "pre" said before the corner, "extras" after it (its shape first), as chosen; a
                    # warning after it is an early call for the corner after
                    **_words(ed.get("extras") or [], ed.get("pre") or []),
                    # the conjunction chosen on the corner before (the builder says it instead of its own rule)
                    **({"link": asked_link} if asked_link in ("into", "and") else {}),
                    "edited": bool(ed),
                    **({"edit_index": ed["index"]} if "index" in ed else {}),
                    **({"added": True} if ed.get("add") else {}),
                    "angle": int(round(abs(turn))),
                    "corner_start_m": round(float(t[i] - start_m), 1),
                    "corner_end_m": round(float(t[j] - start_m), 1),
                    # the corner's span on the gate scale: the builder places the row here instead of searching
                    "corner_start_gate": gate(t[i]),
                    "corner_end_gate": gate(t[j]),
                    "min_radius_m": round(rmin, 1),
                }
            )
        if gi + 1 < len(groups):
            gap = t[groups[gi + 1][0][0]] - t[g[-1][1]]
            if gap >= MIN_DISTANCE_CALL:
                sub += 1
                tokens.append(
                    {**base, "subcall": sub, "kind": "distance", "distance_call_m": float(round(gap / 10) * 10)}
                )
    fin = finish_m - FINISH_LEAD
    tokens.append(
        {"call": len(groups) + 1, "subcall": 1, "kind": "finish", "gate_distance": gate(fin),
         "distance_m": round(float(fin - start_m), 1), "modifiers": []}
    )  # fmt: skip
    return {
        "source": "geometry (acr-map-generator, LiDAR centreline)",
        "distance_origin": "start_line",
        "start_gate_distance": gate(start_m),
        "finish_call_distance_m": round(float(fin - start_m), 1),
        "tokens": tokens,
        "raw": [],
    }


def _modifiers(ed: dict) -> list[str]:
    """The corner token's modifiers (builder: [modifiers] in config/pacenote-map.toml), in the order they are said."""
    change = ed.get("change")
    late = bool(change) and change[:7] == "tighten" and change[7:8].isdigit() and change.endswith("_late")
    change_mods = [change[: -len("_late")], "late"] if late else ([change] if change else [])
    return [m for m in (ed.get("plus_minus"), ed.get("length"), *change_mods, ed.get("cut")) if m]


def _words(extras: list[str], pre: list[str] = ()) -> dict:
    """An edit's words as the token has them: pre before the corner, as chosen; extras after it, its shape first."""
    from ..core.pacenote_words import order_words

    turn, rest = order_words(extras)
    return {**({"pre": list(pre)} if pre else {}), **({"extras": turn + rest} if turn or rest else {})}


def into_max_m() -> float:
    """The builder's rule for corners linked in one call: a gap below this (m) is "Into", else "And"
    (builder/config/pacenote-map.toml, [layout] into_max_m)."""
    import tomllib

    from ..core.paths import INSTALL_DIR

    path = INSTALL_DIR / "builder" / "config" / "pacenote-map.toml"
    try:
        return float(tomllib.loads(path.read_text(encoding="utf-8"))["layout"]["into_max_m"])
    except (OSError, KeyError, ValueError):
        return 15.0


def link_words(tokens: list[dict]) -> None:
    """Each corner linked to the one before it in its call gets "link": "into" or "and", as the builder will say it."""
    limit = into_max_m()
    prev = None
    for tok in tokens:
        spots = ("corner", "note")
        linked = tok["kind"] in spots and prev is not None and prev["call"] == tok["call"] and prev["kind"] in spots
        if linked and "link" not in tok:  # a link chosen by hand stays
            tok["link"] = "into" if tok["corner_start_m"] - prev["corner_end_m"] < limit else "and"
        prev = tok


def call_label(tok: dict) -> str:
    """A corner as the game shows it: the grade first, then the side ("2R", "HPL", "KinkR"), then plus / minus, the
    cut (DC for don't cut) and the words after it. Other tokens: the distance, or the kind."""
    from ..core.pacenote_words import PLUS_MINUS, grade_label, modifier_words

    if tok["kind"] == "corner":
        mods = tok.get("modifiers", [])
        words = {**modifier_words(), "late": ("Late", "late", ("Late",))}
        pm = "".join(PLUS_MINUS[m][0] for m in mods if m in PLUS_MINUS)
        cut = [words[m][0] for m in mods if m in words and m not in PLUS_MINUS]
        from ..core.pacenote_words import order_words

        turn, rest = order_words(tok.get("extras", []))
        return " ".join([*tok.get("pre", []), grade_label(tok["severity"], tok["direction"]) + pm, *cut, *turn, *rest])
    if tok["kind"] == "note":
        return " ".join([*tok.get("pre", []), *tok.get("extras", [])])
    if tok["kind"] == "distance":
        return str(int(tok["distance_call_m"]))
    return tok["kind"]


def summary(p: dict) -> str:
    kinds: dict[str, int] = {}
    for tok in p["tokens"]:
        key = call_label({**tok, "modifiers": [], "extras": []}) if tok["kind"] == "corner" else tok["kind"]
        kinds[key] = kinds.get(key, 0) + 1
    calls = len({tok["call"] for tok in p["tokens"]})
    linked = sum(1 for tok in p["tokens"] if tok["kind"] == "corner" and tok["subcall"] > 1)
    corners = sum(1 for tok in p["tokens"] if tok["kind"] == "corner")
    return f"{len(p['tokens'])} tokens in {calls} calls: {corners} corners ({linked} linked), {kinds.get('distance', 0)} distances"
