"""Draw the driver's view of a stage twice: the ground as the builder draws it now, and with gradual transitions.

    uv run python scripts/ground_blend_preview.py <stage_ir folder> <m along the centreline> <textures> <out.png> [yaw]

A simulation, nothing here is read by a build. Each triangle of the native ground has one texture, by its slope (grass,
dirt from 35 degrees, rock from 55), so a bank near a threshold ends in spikes as big as its triangles. Above, that;
below, what the builder could do with its opaque one-texture material: the triangles of a transition cut in 4 x 4 (8 x 8
the big ones), each part with one of 16 ready-mixed textures by its smoothed slope.

Only the ground, the road and a sky: no trees, plants or shadows, the light and the asphalt made up, one texture a class
(the build mixes two of grass and of dirt). yaw: degrees to the right of the road's direction (default 14).

<textures>: the game's, decoded by the builder's tool (they stay on this machine):

    acr-ref tex-out --game <game> --usmap <usmap> --out <textures> T_Uncut_Grass_B T_Uncut_Grass_N T_TrampledSoil_BC
        T_TrampledSoil_N T_Rock_Surface_rmshykp0_2K_D T_Rock_Surface_rmshykp0_2K_N
"""

import json
import struct
import sys
from pathlib import Path

import numpy as np
from PIL import Image
from scipy import ndimage as ndi

WIDTH, HEIGHT, SS = 1600, 900, 2  # px, and samples per pixel each way
REACH = 260.0  # m of ground drawn around the camera
EYE, AHEAD, HORIZON = 1.35, 25.0, 0.47  # m above the road; m to the point looked at; of the picture's height
TILE = 4.0  # m: one repeat of a ground texture (native-ground.toml)
DIRT, ROCK = 35.0, 55.0  # degrees: slope_dirt_deg and slope_rock_deg
# the transitions: (middle, half width) in degrees of smoothed slope. Rock's starts early, or little of it is left
DIRT_BAND, ROCK_BAND, FOUND_ROCK_BAND = (35.0, 6.0), (52.5, 5.0), (38.0, 10.0)
LEVELS = 16  # ready-mixed textures per transition
WANDER = 2.2  # degrees the transition's edge wanders
TEXTURES = {
    "grass": ("T_Uncut_Grass_B", "T_Uncut_Grass_N"),
    "dirt": ("T_TrampledSoil_BC", "T_TrampledSoil_N"),
    "rock": ("T_Rock_Surface_rmshykp0_2K_D", "T_Rock_Surface_rmshykp0_2K_N"),
}
GROUND, FOUND_ROCK = "GRS+", "GroundRock"  # surface codes of the plain terrain and of the bare rock found in the LiDAR
PLAIN = {"RoadLine": 0.75, "DitchConcreteHard": 0.33, "VergeEdge": 0.2, "DB0+": 0.2}  # grey of the other codes
ASPHALT = 0.085  # ... and of any not listed
COMPONENT = {5126: "<f4", 5125: "<u4", 5123: "<u2", 5121: "u1"}
ACROSS = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4}


def unit(a):
    return a / np.maximum(np.linalg.norm(a, axis=-1, keepdims=True), 1e-9)


def slope(normal):
    return np.degrees(np.arccos(np.clip(np.abs(unit(normal)[..., 1]), 0, 1)))


def read_glb(path: Path):
    """collision.glb: points (n, 3), triangles (m, 3), each triangle's material, the materials' names."""
    b = path.read_bytes()
    n = struct.unpack("<I", b[12:16])[0]
    g, start = json.loads(b[20 : 20 + n]), 28 + n

    def accessor(i):
        a = g["accessors"][i]
        v, k = g["bufferViews"][a["bufferView"]], ACROSS[a["type"]]
        at = start + v.get("byteOffset", 0) + a.get("byteOffset", 0)
        return np.frombuffer(b, COMPONENT[a["componentType"]], a["count"] * k, at).reshape(-1, k)

    pos, tri, mat, first, total = [], [], [], {}, 0
    for prim in (p for m in g["meshes"] for p in m["primitives"]):
        i = prim["attributes"]["POSITION"]
        if i not in first:
            first[i] = total
            pos.append(accessor(i))
            total += len(pos[-1])
        tri.append(accessor(prim["indices"]).reshape(-1, 3).astype(np.int64) + first[i])
        mat.append(np.full(len(tri[-1]), prim["material"]))
    return np.vstack(pos).astype(float), np.vstack(tri), np.concatenate(mat), [m["name"] for m in g["materials"]]


def smooth_slope(pos, tri, normal):
    """Each point's slope, its normal averaged once with its neighbours' (points at one place taken as one)."""
    place = np.unique(np.round(pos, 3), axis=0, return_inverse=True)[1].ravel()
    n = np.zeros((place.max() + 1, 3))
    np.add.at(n, place, normal)
    n = unit(n)
    a, b = place[tri].ravel(), place[np.roll(tri, -1, axis=1)].ravel()
    out = n.copy()
    np.add.at(out, np.r_[a, b], n[np.r_[b, a]])
    return slope(out)[place]


def raster(x, y, z, width, height):
    """What each pixel sees: the triangle (-1: none), its weights of the three corners, 1 / distance ahead."""
    depth, seen = np.zeros((height, width)), np.full((height, width), -1)
    weights = np.zeros((height, width, 3), "f4")
    on = (z > 0.4).all(1) & (x.max(1) > 0) & (x.min(1) < width) & (y.max(1) > 0) & (y.min(1) < height)
    for i in np.flatnonzero(on):
        (xa, xb, xc), (ya, yb, yc), (za, zb, zc) = x[i], y[i], z[i]
        x0, x1 = max(int(x[i].min()), 0), min(int(x[i].max()) + 1, width - 1)
        y0, y1 = max(int(y[i].min()), 0), min(int(y[i].max()) + 1, height - 1)
        area = (yb - yc) * (xa - xc) + (xc - xb) * (ya - yc)
        if abs(area) < 1e-9 or x1 < x0 or y1 < y0:
            continue
        py, px = np.mgrid[y0 : y1 + 1, x0 : x1 + 1]
        a = ((yb - yc) * (px - xc) + (xc - xb) * (py - yc)) / area
        b = ((yc - ya) * (px - xc) + (xa - xc) * (py - yc)) / area
        c = 1 - a - b
        near = a / za + b / zb + c / zc
        box = np.s_[y0 : y1 + 1, x0 : x1 + 1]
        m = (a >= -1e-3) & (b >= -1e-3) & (c >= -1e-3) & (near > depth[box])
        depth[box][m], seen[box][m] = near[m], i
        weights[box][m] = np.stack([a / za / near, b / zb / near, c / zc / near], -1)[m]
    return seen, weights, depth


def texture(folder: Path, name: str, colour: bool) -> list[np.ndarray]:
    """A texture's mips, the biggest first; a colour one in linear light."""
    path = next(folder.glob(f"{name}.*.rgba"), None)
    if path is None:
        sys.exit(f"{name} is not in {folder}: see acr-ref tex-out at the top of this script")
    w, h = map(int, path.name.split(".")[-2].split("x"))
    a = np.fromfile(path, "u1").reshape(h, w, 4)[..., :3] / 255.0
    out = [a**2.2 if colour else a]
    while min(out[-1].shape[:2]) > 4:
        q = out[-1]
        out.append((q[::2, ::2] + q[1::2, ::2] + q[::2, 1::2] + q[1::2, 1::2]) / 4)
    return out


def sample(mips, uv, footprint):
    """The texture at uv (repeats), between texels and between mips. footprint: repeats across one sample."""
    level = np.clip(np.log2(np.maximum(footprint * mips[0].shape[0], 1)), 0, len(mips) - 1.001)
    out = np.zeros((len(uv), 3))
    for up in (0, 1):
        at = level.astype(int) + up
        share = 1 - np.abs(level - at)
        for k in np.unique(at):
            m, a = at == k, mips[k]
            h, w = a.shape[:2]
            q = uv[m] * (w, h)
            i = np.floor(q).astype(int)
            fx, fy = (q - i).T[..., None]
            (x0, y0), (x1, y1) = (i % (w, h)).T, ((i + 1) % (w, h)).T
            near, far = a[y0, x0] * (1 - fx) + a[y0, x1] * fx, a[y1, x0] * (1 - fx) + a[y1, x1] * fx
            out[m] += (near * (1 - fy) + far * fy) * share[m, None]
    return out


def mix(a, b, w):
    """Two (colour, normal) samples, b's share w, its light grains showing first."""
    la, lb = (s[0].mean(1) ** 0.45 for s in (a, b))
    h = np.clip(w * 1.6 - 0.2 + (lb - lb.mean()) * 1.6 - (la - la.mean()) * 0.8, 0, 1)
    h = np.where(w <= 0, 0, np.where(w >= 1, 1, h))
    h = (h * h * (3 - 2 * h))[:, None]
    return a[0] * (1 - h) + b[0] * h, a[1] * (1 - h) + b[1] * h


def main(ir: Path, along: float, textures: Path, out: Path, yaw: float = 14.0) -> None:
    line = np.array(json.loads((ir / "stage.json").read_text(encoding="utf-8"))["centreline"], float)
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(line, axis=0), axis=1))]

    def on_line(q):
        return np.array([np.interp(q, s, line[:, k]) for k in range(3)])

    eye = on_line(along) + [0, EYE, 0]
    pos, tri, mat, names = read_glb(ir / "collision.glb")
    middle = pos[tri].mean(1)
    k = np.hypot(middle[:, 0] - eye[0], middle[:, 2] - eye[2]) < REACH
    tri, mat = tri[k], mat[k]
    used, tri = np.unique(tri, return_inverse=True)
    pos, tri = pos[used], tri.reshape(-1, 3)
    code = np.array(names)[mat]
    ground, found = code == GROUND, code == FOUND_ROCK

    face = np.cross(pos[tri[:, 1]] - pos[tri[:, 0]], pos[tri[:, 2]] - pos[tri[:, 0]])
    face *= np.where(face[:, 1:2] < 0, -1, 1)
    smooth, all_smooth = np.zeros_like(pos), np.zeros_like(pos)
    for j in range(3):
        np.add.at(smooth, tri[ground, j], face[ground])  # as the builder: the terrain section's triangles alone
        np.add.at(all_smooth, tri[:, j], face)
    steep = slope(unit(smooth)[tri].sum(1))
    point_slope = smooth_slope(pos, tri[ground | found], smooth)

    # the camera, and what each sample of the picture sees
    ahead = unit((on_line(along + AHEAD) - eye) * [1, 0, 1])
    right, turn = np.cross(ahead, [0, 1, 0]), np.radians(yaw)
    ahead = ahead * np.cos(turn) + right * np.sin(turn)
    right = np.cross(ahead, [0, 1, 0])
    w, h = WIDTH * SS, HEIGHT * SS
    focal = w / 2
    view = (pos[tri] - eye) @ np.stack([right, [0, 1, 0], ahead]).T
    far = np.maximum(view[..., 2], 0.1)
    seen, weights, depth = raster(
        w / 2 + focal * view[..., 0] / far, h * HORIZON - focal * view[..., 1] / far, view[..., 2], w, h
    )
    hit = seen >= 0
    t, b, dist = seen[hit], weights[hit], 1 / depth[hit]
    corners = pos[tri[t]]
    p = (corners * b[..., None]).sum(1)
    normal = unit((unit(all_smooth)[tri[t]] * b[..., None]).sum(1))

    # box projection, as the builder's: the plane the triangle faces most
    axis = np.argmax(np.abs(face[t]), 1)[:, None]
    uv = np.where(axis == 1, p[:, [0, 2]], np.where(axis == 0, p[:, [2, 1]], p[:, [0, 1]]))
    along_u = np.where(axis == 0, [[0, 0, 1.0]], [[1.0, 0, 0]])
    along_v = np.where(axis == 1, [[0, 0, 1.0]], [[0, 1.0, 0]])
    print_m = dist / focal * 1.5 / TILE
    grass, dirt, rock = (
        (
            sample(texture(textures, c, True), uv / TILE, print_m),
            sample(texture(textures, n, False), uv / TILE, print_m)[:, :2] * 2 - 1,
        )
        for c, n in TEXTURES.values()
    )

    def now():
        is_rock = (found[t] | (steep[t] >= ROCK))[:, None]
        is_dirt = (steep[t] >= DIRT)[:, None]
        return tuple(np.where(is_rock, r, np.where(is_dirt, d, g)) for g, d, r in zip(grass, dirt, rock))

    def gradual():
        n = np.where(np.linalg.norm(face[t], axis=1) > 8, 8, 4)[:, None]  # over 4 m²: 8 x 8 parts
        q = np.floor(np.clip(b, 0, 0.9999) * n)
        part = q + np.where(q.sum(1) >= n[:, 0] - 1, 1 / 3, 2 / 3)[:, None]
        part /= part.sum(1, keepdims=True)
        x, y, z = (corners * part[..., None]).sum(1).T
        wander = WANDER * np.sin(x * 0.45 + 1.3 * np.sin(z * 0.31)) * np.sin(z * 0.38 + y * 0.5)
        deg = (point_slope[tri[t]] * part).sum(1) + wander

        def level(band):
            return np.round(np.clip((deg - band[0]) / (2 * band[1]) + 0.5, 0, 1) * LEVELS) / LEVELS

        rocky = np.maximum(level(ROCK_BAND), np.where(found[t], level(FOUND_ROCK_BAND), 0))
        return mix(mix(grass, dirt, level(DIRT_BAND)), rock, rocky)

    grain = ndi.gaussian_filter(np.random.default_rng(1).random((1024, 1024)), 2, mode="wrap")
    grain = (grain - grain.mean()) / grain.std()
    i = (uv / 6.0 * 1024).astype(int) % 1024
    grey = np.array([PLAIN.get(n, ASPHALT) for n in names])[mat[t]] * (1 + 0.10 * grain[i[:, 1], i[:, 0]])
    plain = ~(ground | found)[t][:, None]
    sun = unit(ahead * 0.35 + right * 0.45 + [0, 0.8, 0])

    def picture(ground_look):
        colour, bump = ground_look
        colour, bump = np.where(plain, grey[:, None], colour), np.where(plain, 0, bump)
        n = unit(normal + 0.6 * (along_u * bump[:, :1] - along_v * bump[:, 1:]))
        light = np.clip(n @ sun, 0, 1)[:, None] * [1.75, 1.62, 1.42] + (0.55 + 0.45 * n[:, 1:2]) * [0.40, 0.47, 0.58]
        haze = 1 - np.exp(-dist / 900)[:, None]
        im = np.empty((h, w, 3))
        im[:] = np.array([0.12, 0.24, 0.50]) + np.linspace(0, 1, h)[:, None, None] * [0.35, 0.35, 0.3]
        im[hit] = colour * light * (1 - haze) + haze * [0.30, 0.42, 0.60]
        im = im.reshape(HEIGHT, SS, WIDTH, SS, 3).mean((1, 3)) * 1.25
        return (np.clip(im / (1 + im * 0.35), 0, 1) ** (1 / 2.2) * 255).astype("u1")

    Image.fromarray(np.vstack([picture(now()), picture(gradual())])).save(out)
    print(f"{out}: above as it is drawn now, below with gradual transitions")


if __name__ == "__main__":
    if len(sys.argv) not in (5, 6):
        sys.exit(__doc__)
    main(Path(sys.argv[1]), float(sys.argv[2]), Path(sys.argv[3]), Path(sys.argv[4]), *map(float, sys.argv[5:]))
