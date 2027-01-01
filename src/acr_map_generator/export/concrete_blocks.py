"""Concrete blocks beside a mountain road (malecones; [roadside] concrete_block, #601): the block's shape and its texture.

A block is LENGTH x HEIGHT x THICK m, painted white and worn: rounded edges, small pieces broken off them, the paint peeling
down to the concrete, rain streaks, soil at the foot. No standard for them was found. The height and the thickness follow a
2022 project of the Cabildo de Gran Canaria that removes old ones (0.55 m high, 0.36 m wide in its volumes, 75 % of a run's
length solid); the length and the gap are read off photos of the CA-9104 (Puerto de las Palomas).

Everything is made here from fixed seeds: VARIANTS meshes of up to about 200 triangles and one atlas (TEXTURE), a band per variant:
its walls on the left half (both long sides and both ends read the same picture), its top and a patch of bare concrete, for
where an edge broke off, on the right half. export/roadside.py places them; the builder draws the mesh with its own UVs in
that texture (a template's acr_texture)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

import numpy as np
from scipy.ndimage import gaussian_filter, zoom

from .dds import write_bc1_dds

LENGTH, HEIGHT, THICK = 1.5, 0.55, 0.4  # m
GAP = 0.5  # m between two blocks
FOOTING = 0.8  # m the block goes on below its foot: no gap where the ground falls away behind it
TEXTURE = "render/concrete_block.dds"  # in the Stage IR folder
SIZE = 1024  # px, square
# (share of the blocks, share of the paint gone, how many corners are broken off, cracks, seed)
VARIANTS = ((0.38, 0.04, 1, 0, 11), (0.34, 0.09, 1, 1, 23), (0.22, 0.20, 2, 1, 37), (0.06, 0.93, 2, 1, 53))
SHARES = np.array([v[0] for v in VARIANTS])
MATERIALS = ("concrete_block", "concrete_block", "concrete_block", "concrete_block_bare")  # the 3D view's colours

BAND = SIZE // len(VARIANTS)  # px: a variant's height in the atlas
HALF = SIZE // 2
CAP = 136  # px: the top's height in its band, the bare concrete below it
INSET = 4  # px kept clear at a picture's border (the smaller mips blend neighbours)


def _noise(rng, h: int, w: int, cell: float) -> np.ndarray:
    """Smooth noise 0..1 over h x w px, its bumps about `cell` px across."""
    grid = rng.random((int(np.ceil(h / cell)) + 3, int(np.ceil(w / cell)) + 3))
    big = zoom(grid, (cell, cell), order=1 if cell < 3 else 3)
    y, x = int(cell), int(cell)
    return np.clip(big[y : y + h, x : x + w], 0.0, 1.0)


def _fractal(rng, h: int, w: int, cells=(48, 24, 12, 6, 3)) -> np.ndarray:
    """Noise of several sizes together, evened out to 0..1 by rank: a share p of it lies under p."""
    v = sum(_noise(rng, h, w, c) * c**0.6 for c in cells)
    rank = np.empty(v.size)
    rank[np.argsort(v, axis=None)] = np.linspace(0.0, 1.0, v.size)
    return rank.reshape(v.shape)


def _bare(rng, h: int, w: int) -> np.ndarray:
    """Old concrete, sRGB floats: grey, blotched, with pits and pebbles showing."""
    tone = 146 + 26 * (_fractal(rng, h, w) - 0.5) + 10 * (rng.random((h, w)) - 0.5)
    img = tone[..., None] * np.array([1.0, 0.975, 0.925])
    spots = _noise(rng, h, w, 4)
    img[spots > 0.86] *= 0.74  # pits
    img[spots < 0.10] *= 1.13  # pebbles
    return img


def _crack(rng, h: int, w: int) -> np.ndarray:
    """A crack from the top edge down, 0..1."""
    line = np.zeros((h, w))
    x, dx = rng.uniform(0.2, 0.8) * w, 0.0
    for y in range(int(h * rng.uniform(0.45, 0.9))):
        dx = 0.8 * dx + rng.normal(0.0, 0.7)
        x = float(np.clip(x + dx, 1, w - 2))
        line[y, int(x) : int(x) + 2] = 1.0
    return np.clip(gaussian_filter(line, 0.6) * 1.6, 0.0, 1.0)


def _painted(rng, h: int, w: int, gone: float, edge: np.ndarray) -> np.ndarray:
    """White paint over old concrete, `gone` of it peeled off, sooner where `edge` (0..1) is high."""
    bare = _bare(rng, h, w)
    white = 219 + 12 * (_fractal(rng, h, w, (96, 40, 16)) - 0.5) + 5 * (rng.random((h, w)) - 0.5)
    white = white[..., None] * np.array([1.0, 0.99, 0.955])
    keep = _fractal(rng, h, w) - 0.55 * edge
    level = np.quantile(keep, gone)
    paint = np.clip((keep - level) / 0.02, 0.0, 1.0)[..., None]
    rim = np.exp(-(((keep - level) / 0.035) ** 2))[..., None]  # dirt along the paint's broken edge
    return (bare * (1 - paint) + white * paint) * (1 - 0.16 * rim)


def _wall(rng, gone: float, cracks: int) -> np.ndarray:
    """A variant's side, BAND x HALF px: from the top edge down to the footing's lower end."""
    h, w = BAND, HALF
    foot = int(round(h * HEIGHT / (HEIGHT + FOOTING)))  # the ground's row
    y, x = np.mgrid[0:h, 0:w].astype(float)
    m = (y / foot, np.minimum(x, w - 1 - x) / w * LENGTH)  # 0 top .. 1 ground; m to the nearer end
    edge = np.maximum.reduce([np.exp(-m[0] / 0.10), np.exp(-m[1] / 0.05), np.exp(-np.abs(1 - m[0]) / 0.14)])
    img = _painted(rng, h, w, gone, edge)
    # rain streaks: narrow columns running down from the top, fading
    col = gaussian_filter(rng.random(w), 2.5)
    col = np.clip((col - np.quantile(col, 0.72)) / (np.ptp(col) + 1e-9) * 2.5, 0.0, 1.0)
    reach = np.interp(np.arange(w), np.linspace(0, w - 1, 24), rng.uniform(0.3, 1.0, 24))
    streak = col[None, :] * np.clip(1 - m[0] / reach[None, :], 0.0, 1.0)
    img *= 1 - 0.24 * streak[..., None] * np.array([0.85, 1.0, 1.2])
    for _ in range(cracks):
        img *= 1 - 0.45 * _crack(rng, h, w)[..., None]
    # soil splashed up from the ground, solid below it
    up = 0.10 + 0.16 * _noise(rng, 1, w, 30)[0]
    soil = np.clip((m[0] - (1 - up[None, :])) / up[None, :], 0.0, 1.0) ** 1.6
    soil = np.clip(soil * (0.55 + 0.7 * _fractal(rng, h, w)), 0.0, 0.85)[..., None]
    return img * (1 - soil) + np.array([112.0, 96.0, 74.0]) * soil


def _top(rng, gone: float) -> np.ndarray:
    """A variant's top, CAP x HALF px: the paint worn along its edges, dust and lichen on it."""
    h, w = CAP, HALF
    y, x = np.mgrid[0:h, 0:w].astype(float)
    near = np.minimum(np.minimum(y, h - 1 - y) / h * THICK, np.minimum(x, w - 1 - x) / w * LENGTH)
    img = _painted(rng, h, w, min(gone * 1.25, 0.97), np.exp(-near / 0.04))
    dust = np.clip(_fractal(rng, h, w, (64, 28, 10)) - 0.55, 0.0, 1.0)[..., None]
    return img * (1 - 0.5 * dust) + np.array([120.0, 114.0, 92.0]) * 0.5 * dust


@lru_cache(maxsize=1)
def atlas() -> np.ndarray:
    """The blocks' texture, SIZE x SIZE x 3 sRGB uint8."""
    img = np.zeros((SIZE, SIZE, 3))
    for k, (_, gone, _, cracks, seed) in enumerate(VARIANTS):
        rng = np.random.default_rng(seed)
        y = k * BAND
        img[y : y + BAND, :HALF] = _wall(rng, gone, cracks)
        img[y : y + CAP, HALF:] = _top(rng, gone)
        img[y + CAP : y + BAND, HALF:] = _bare(rng, BAND - CAP, HALF)
    return np.clip(np.rint(img), 0, 255).astype(np.uint8)


def write_texture(ir_dir: Path) -> int:
    """TEXTURE in the Stage IR folder; its size in bytes."""
    path = Path(ir_dir) / TEXTURE
    path.parent.mkdir(parents=True, exist_ok=True)
    return write_bc1_dds(path, atlas())


def _uv(rect: tuple[float, float, float, float], u: np.ndarray, v: np.ndarray) -> np.ndarray:
    """u, v (0..1) in a picture of the atlas (x0, y0, x1, y1 px), INSET px clear of its border."""
    x0, y0, x1, y1 = rect
    x = x0 + INSET + np.clip(u, 0, 1) * (x1 - x0 - 2 * INSET)
    y = y0 + INSET + np.clip(v, 0, 1) * (y1 - y0 - 2 * INSET)
    return np.column_stack([x, y]) / SIZE


ROUND = 0.014  # m: how round the edges and the upright corners are
STEEP = np.sqrt(0.5)


def _outline(s: float) -> tuple[np.ndarray, np.ndarray]:
    """(x, z) and the outward direction s m round a block's plan (ROUND corners), from the middle of an end's face."""
    hx, hz, r = LENGTH / 2, THICK / 2, ROUND
    side, end, bend = 2 * (hx - r), 2 * (hz - r), r * np.pi / 2
    s = (s + end / 2) % (2 * (side + end + 2 * bend))
    turn = 0.0 if s < side + end + 2 * bend else 1.0
    s -= turn * (side + end + 2 * bend)
    if s < end:
        at, out = (hx, s - end / 2), (1.0, 0.0)
    elif s < end + bend:
        a = (s - end) / r
        at, out = (hx - r + r * np.cos(a), hz - r + r * np.sin(a)), (np.cos(a), np.sin(a))
    elif s < end + bend + side:
        at, out = (hx - r - (s - end - bend), hz), (0.0, 1.0)
    else:
        a = (s - end - bend - side) / r
        at, out = (-hx + r - r * np.sin(a), hz - r + r * np.cos(a)), (-np.sin(a), np.cos(a))
    flip = 1.0 - 2.0 * turn
    return flip * np.array(at), flip * np.array(out)


def block_mesh(variant: int) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(positions, normals, triangles, UVs) of a variant: x along the road, y up from its foot, z across, its middle at the
    origin, open below. Upright walls from the footing, rounded edges (smooth shaded) and a level top. Here and there a
    piece is broken off an edge or a corner, a hand's width or less: rough, flat shaded, bare concrete; the edge beside it
    stays as it was."""
    _, _, broken, _, seed = VARIANTS[variant]
    rng = np.random.default_rng(1000 + seed)
    side, end, bend = LENGTH - 2 * ROUND, THICK - 2 * ROUND, ROUND * np.pi / 2
    half = side + end + 2 * bend
    around = 2 * half
    corners = [end / 2 + bend / 2, end / 2 + 1.5 * bend + side]
    corners += [c + half for c in corners]
    # (m round the block, half its width, its depth, the way it goes in: a corner's across it) of each broken piece
    chips = [(corners[k], rng.uniform(0.06, 0.11), rng.uniform(0.03, 0.055)) for k in rng.permutation(4)[:broken]]
    for k in range(broken):  # and as many small ones on the long edges, clear of the corners
        at = end / 2 + bend + side * (0.5 + rng.uniform(-0.25, 0.25)) + half * ((k + variant) % 2)
        chips.append((at, rng.uniform(0.04, 0.10), rng.uniform(0.012, 0.03)))
    stops = [c + d * bend / 2 for c in corners for d in (-1, 0, 1)]
    for at, w, _ in chips:
        stops += [at + w * k for k in (-1.0, *(np.array([-0.55, 0.0, 0.5]) + rng.uniform(-0.12, 0.12, 3)), 1.0)]
    stops = np.sort(np.mod(stops, around))
    stops = stops[np.diff(stops, append=stops[0] + around) > 0.004]
    n = len(stops)

    deep, inward, mine = np.zeros(n), np.zeros((n, 2)), np.full(n, -1)
    ring, out = (np.array(v) for v in zip(*(_outline(s) for s in stops)))
    inward[:] = -out
    for k, (at, w, d) in enumerate(chips):
        off = (stops - at + half) % around - half
        near = np.abs(off) < w * 0.999
        deep[near] = d * (1 - (off[near] / w) ** 2) * rng.uniform(0.75, 1.15, near.sum())
        inward[near] = -_outline(at)[1]
        mine[near] = k
    rough = np.where(mine >= 0, rng.uniform(0.10, 0.45, n) * deep, 0.0)
    b = ROUND
    rows = [  # the edge from the wall to the top: (m inwards, m below the top)
        (np.zeros(n), b + deep),
        (b * (1 - STEEP) + 0.45 * deep + rough, b * (1 - STEEP) + 0.5 * deep + rough),
        (b + 0.9 * deep, np.zeros(n)),
    ]
    rows = [
        np.column_stack([ring[:, 0] + inward[:, 0] * i, HEIGHT - y, ring[:, 1] + inward[:, 1] * i]) for i, y in rows
    ]
    foot = np.column_stack([ring[:, 0], np.full(n, -FOOTING), ring[:, 1]])
    flat_out, up = np.column_stack([out[:, 0], np.zeros(n), out[:, 1]]), np.array([0.0, 1.0, 0.0])
    smooth = [flat_out, (flat_out + up) * STEEP, np.tile(up, (n, 1))]

    y_band = variant * BAND
    wall = (0, y_band, HALF, y_band + BAND)
    top = (HALF, y_band, SIZE, y_band + CAP)
    raw = (HALF, y_band + CAP, SIZE, y_band + BAND)
    pos, nrm, uvs, tri = [], [], [], []

    def face(p: np.ndarray, uv: np.ndarray, normals: np.ndarray | None) -> None:
        """A triangle or a quad, wound to face out of the block; flat shaded without normals."""
        for t in ((0, 1, 2), (0, 2, 3))[: len(p) - 2]:
            q, w = p[list(t)], uv[list(t)]
            normal = np.cross(q[1] - q[0], q[2] - q[0])
            size = np.linalg.norm(normal)
            if size < 1e-9:
                continue
            pos.append(q)
            uvs.append(w)
            nrm.append(np.tile(normal / size, (3, 1)) if normals is None else normals[list(t)])
            tri.append(np.arange(3) + 3 * len(tri))

    def on_top(p: np.ndarray) -> np.ndarray:
        return _uv(top, (p[:, 0] + LENGTH / 2) / LENGTH, (p[:, 2] + THICK / 2) / THICK)

    slope = np.vstack(
        [np.zeros(n), *np.cumsum([np.linalg.norm(q - p, axis=1) for p, q in zip(rows, rows[1:])], axis=0)]
    )
    for i in range(n):
        j = (i + 1) % n
        p = np.array([foot[j], foot[i], rows[0][i], rows[0][j]])
        is_end = abs(p[1, 0] - p[0, 0]) < abs(
            p[1, 2] - p[0, 2]
        )  # an end: its picture is the first THICK m of the side's
        u = (p[:, 2] + THICK / 2) / LENGTH if is_end else (p[:, 0] + LENGTH / 2) / LENGTH
        face(p, _uv(wall, u, (HEIGHT - p[:, 1]) / (HEIGHT + FOOTING)), flat_out[[j, i, i, j]])
        chip = max(mine[i], mine[j])
        for r in (0, 1):
            p = np.array([rows[r][j], rows[r][i], rows[r + 1][i], rows[r + 1][j]])
            if chip < 0:
                face(p, on_top(p), np.array([smooth[r][j], smooth[r][i], smooth[r + 1][i], smooth[r + 1][j]]))
                continue
            # its bare concrete to scale, each triangle laid flat from the quad's first corner on (i, the lower row)
            u0 = 0.2 + 0.15 * chip + ((stops[i] - chips[chip][0] + half) % around - half) / LENGTH
            v0 = 0.35 + slope[r][i] / 0.35
            for q in (p[[0, 1, 2]], p[[0, 2, 3]]):
                normal = np.cross(q[1] - q[0], q[2] - q[0])
                if np.linalg.norm(normal) < 1e-9:
                    continue
                x = np.cross(up, normal)
                x = x / np.linalg.norm(x) if np.linalg.norm(x) > 1e-9 else np.array([1.0, 0.0, 0.0])
                y = np.cross(normal / np.linalg.norm(normal), x)
                face(q, _uv(raw, u0 + (q - p[1]) @ x / LENGTH, v0 - (q - p[1]) @ y / 0.35), None)
        p = np.array([rows[2][j], rows[2][i], [0.0, HEIGHT, 0.0]])
        face(p, on_top(p), np.tile(up, (3, 1)))
    return np.vstack(pos), np.vstack(nrm), np.array(tri, dtype=np.int64), np.vstack(uvs)


def pick(rng, n: int) -> np.ndarray:
    """The variant of each of n blocks in a row, by their shares, never the same twice running."""
    out: list[int] = []
    for _ in range(n):
        p = SHARES.copy()
        if out:
            p[out[-1]] = 0.0
        out.append(int(rng.choice(len(p), p=p / p.sum())))
    return np.array(out, dtype=int)
