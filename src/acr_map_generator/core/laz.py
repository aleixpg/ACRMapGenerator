"""Reading a whole LAZ (or LAS) file from the disk: for point cloud providers whose files have no spatial index (not
COPC), so each is downloaded whole and read here (core/copc.py reads only the chunks near a line).

LAS 1.2-1.4, point formats 0-10: x, y, z, intensity, the returns and the classification (ASPRS: 2 is ground).
Decompressed on all cores and, for point formats 6-10, only those fields (a 400 MB, 28 M point ICGC tile: 1.4 s instead
of 22 s); the serial path, in batches, where that fails. Also: points near a line (`near`) and a resumable download
(`download`) for the providers that read whole files.
"""

from __future__ import annotations

import hashlib
import io
import os
import struct
import zipfile
from pathlib import Path

import lazrs
import numpy as np
import requests

from .copc import Points

BATCH = 50_000  # points decompressed at a time
# The ground's ASPRS classes: 2, and 8, LAS 1.2's model key points (ground points kept for the terrain model, as the
# ICGC's are). The point cloud step's road intensity and the scenery's ground both take these.
GROUND_CLASSES = (2, 8)


def _dtype(fmt: int, record_len: int) -> np.dtype:
    """The fields read, at their offsets in a point record: formats 6-10 differ from 0-5 after the intensity."""
    if fmt >= 6:
        fields = [("X", "<i4", 0), ("Y", "<i4", 4), ("Z", "<i4", 8), ("intensity", "<u2", 12), ("returns", "u1", 14),
                  ("classification", "u1", 16)]  # fmt: skip
    else:
        fields = [("X", "<i4", 0), ("Y", "<i4", 4), ("Z", "<i4", 8), ("intensity", "<u2", 12), ("returns", "u1", 14),
                  ("classification", "u1", 15)]  # fmt: skip
    return np.dtype(
        {"names": [n for n, _, _ in fields], "formats": [f for _, f, _ in fields], "offsets": [o for *_, o in fields],
         "itemsize": record_len}
    )  # fmt: skip


def read(path: Path) -> Points:
    """All the file's points."""
    return _points(*_records(path))


def _records(path: Path) -> tuple[np.ndarray, np.ndarray, np.ndarray, int]:
    """The file's point records (the fields read: _dtype), its scale, its offset and its point format."""
    b = path.read_bytes()
    if b[:4] != b"LASF":
        raise ValueError(f"not a LAS/LAZ file: {path}")
    minor = b[25]
    hdr_size, data_off, n_vlr = struct.unpack_from("<HII", b, 94)
    fmt_byte = b[104]
    fmt, compressed = fmt_byte & 0x3F, bool(fmt_byte & 0x80)
    record_len = struct.unpack_from("<H", b, 105)[0]
    n = struct.unpack_from("<Q", b, 247)[0] if minor >= 4 else struct.unpack_from("<I", b, 107)[0]
    scale = np.array(struct.unpack_from("<3d", b, 131))
    offset = np.array(struct.unpack_from("<3d", b, 155))
    if compressed:
        pos, laszip = hdr_size, None
        for _ in range(n_vlr):
            user = b[pos + 2 : pos + 18].rstrip(b"\0")
            rid, length = struct.unpack_from("<HH", b, pos + 18)
            if user == b"laszip encoded" and rid == 22204:
                laszip = b[pos + 54 : pos + 54 + length]
            pos += 54 + length
        if laszip is None:
            raise ValueError(f"compressed, but no LASzip record: {path}")
        raw = bytearray(n * record_len)
        try:
            _decompress_parallel(b, data_off, laszip, raw, fmt)
        except Exception:  # noqa: BLE001 - the serial path below reads what this one cannot
            src = io.BytesIO(b)
            src.seek(data_off)
            dec = lazrs.LasZipDecompressor(src, laszip)  # in batches: decompress_points() fails on some files
            view = memoryview(raw)
            for k in range(0, n, BATCH):
                dec.decompress_many(view[k * record_len : min(n, k + BATCH) * record_len])
        data = raw
    else:
        data = b[data_off : data_off + n * record_len]
    return np.frombuffer(data, dtype=_dtype(fmt, record_len), count=n), scale, offset, fmt


def _points(p: np.ndarray, scale: np.ndarray, offset: np.ndarray, fmt: int) -> Points:
    """Points from point records (all of a file's, or those kept: near_kept)."""
    r = p["returns"]
    if fmt >= 6:
        last = (r & 0x0F) == (r >> 4)
        cls = p["classification"].copy()
    else:
        last = (r & 0x07) == ((r >> 3) & 0x07)
        cls = p["classification"] & 0x1F
    return Points(
        p["X"] * scale[0] + offset[0],
        p["Y"] * scale[1] + offset[1],
        p["Z"] * scale[2] + offset[2],
        p["intensity"].copy(),
        cls,
        last,
    )


# the fields read (formats 6-10 are stored in layers, each decompressed only when asked for)
SELECTION = (
    lazrs.SELECTIVE_DECOMPRESS_XY_RETURNS_CHANNEL
    | lazrs.SELECTIVE_DECOMPRESS_Z
    | lazrs.SELECTIVE_DECOMPRESS_CLASSIFICATION
    | lazrs.SELECTIVE_DECOMPRESS_INTENSITY
)


def _decompress_parallel(b: bytes, data_off: int, laszip: bytes, raw: bytearray, fmt: int) -> None:
    """All of the file's points into raw, its chunks on all cores; for formats 6-10 only the fields read."""
    src = io.BytesIO(b)
    src.seek(data_off)
    kw = {"selection": lazrs.DecompressionSelection(SELECTION)} if fmt >= 6 else {}
    lazrs.ParLasZipDecompressor(src, laszip, **kw).decompress_many(raw)


NEAR_CELL = 4.0  # m: the grid points are sorted on before the exact distance (near)


def near(p: Points, pts: np.ndarray, band: float) -> Points:
    """The points within `band` m (plan) of any of `pts`. A grid first: a cell wholly within the band keeps its points,
    one wholly beyond drops them; only the points of the cells in between are measured one by one."""
    if not len(p.x) or not len(pts):
        return Points.concat([])
    k = _near_index(p.x, p.y, pts, band)
    return Points(p.x[k], p.y[k], p.z[k], p.intensity[k], p.classification[k], p.last_return[k])


def _near_index(px: np.ndarray, py: np.ndarray, pts: np.ndarray, band: float) -> np.ndarray:
    """The indices (ascending) of the points (px, py) within `band` m of any of `pts` (near)."""
    from scipy.spatial import cKDTree

    lo, hi = pts.min(0) - band, pts.max(0) + band
    box = (px >= lo[0]) & (px <= hi[0]) & (py >= lo[1]) & (py <= hi[1])
    idx = np.flatnonzero(box)
    x, y = px[idx], py[idx]
    keep = np.zeros(len(idx), bool)
    if len(idx):
        x0, y0 = x.min(), y.min()
        ix, iy = ((x - x0) // NEAR_CELL).astype(np.int64), ((y - y0) // NEAR_CELL).astype(np.int64)
        nx = int(ix.max()) + 1
        cell = iy * nx + ix
        cells = np.unique(cell)
        cx = x0 + (cells % nx + 0.5) * NEAR_CELL
        cy = y0 + (cells // nx + 0.5) * NEAR_CELL
        tree = cKDTree(pts)
        dc, _ = tree.query(np.column_stack([cx, cy]))
        r = NEAR_CELL * np.sqrt(0.5)  # a point is at most this far from its cell's centre
        state = np.where(dc + r <= band, 1, np.where(dc - r > band, 0, 2))  # 1 in, 0 out, 2 measure
        st = state[np.searchsorted(cells, cell)]
        keep = st == 1
        m = st == 2
        if m.any():
            d, _ = tree.query(np.column_stack([x[m], y[m]]), distance_upper_bound=band)
            keep[m] = np.isfinite(d)
    return idx[keep]


# Points near a line, kept between builds. Reading a whole file is most of a build's LiDAR time (a 400-850 MB ICGC tile:
# the disk, the decompression of all its points, the distance of each to the line), and the line moves little from one
# build to the next, so the points within the band are kept, with KEEP_MARGIN m more, as the file's point records
# (<keep>/<file>.<n>.npz: 14 bytes a point). A later read whose line lies within KEEP_MARGIN m of the kept one (and
# whose band is no wider) takes its points from them: every point within its band of its line is among them, and
# near() picks the same ones, in the same order, as from the whole file. Which of them the last read kept is kept beside
# (<file>.<n>.sel, _select), so a read with the same line and band measures no point at all.
KEEP_MARGIN = 15.0  # m
KEEP_MAX = 3  # kept reads per file (the stages passing by it, the point cloud step's narrower band): the oldest go
_KEPT = np.dtype([("X", "<i4"), ("Y", "<i4"), ("Z", "<i4"), ("intensity", "<u2"), ("returns", "u1"),
                  ("classification", "u1")])  # fmt: skip


def _within(pts: np.ndarray, box: tuple[float, float, float, float], band: float) -> np.ndarray:
    """The points of pts within `band` m (plan) of the box."""
    dx = np.maximum(np.maximum(box[0] - pts[:, 0], pts[:, 0] - box[2]), 0)
    dy = np.maximum(np.maximum(box[1] - pts[:, 1], pts[:, 1] - box[3]), 0)
    return pts[np.hypot(dx, dy) <= band]


def near_kept(path: Path, pts: np.ndarray, band: float, keep: Path) -> Points:
    """near(read(path), pts, band), from the points kept in `keep` by an earlier read when they hold them all, else
    read from the file (and kept for the next)."""
    from scipy.spatial import cKDTree

    pts = np.ascontiguousarray(np.asarray(pts, float)[:, :2])
    key = hashlib.sha256(pts.tobytes() + repr(float(band)).encode()).hexdigest()  # this read's line and band
    st = path.stat()
    src = np.array([st.st_size, st.st_mtime_ns], np.int64)
    for e in sorted(keep.glob(f"{path.name}.*.npz"), key=lambda f: -f.stat().st_mtime):
        try:
            with np.load(e) as z:
                if not np.array_equal(z["src"], src):  # the file was downloaded again
                    raise ValueError("stale")
                # only the line within the band of the file's points (their extent, `box`) can have points near it
                mine = _within(pts, tuple(z["box"]), band)
                if not len(mine):
                    return Points.concat([])
                off = float(cKDTree(z["line"]).query(mine)[0].max())
                if band + off > float(z["band"]):
                    continue
                recs, scale, offset, fmt, token = z["recs"], z["scale"], z["offset"], int(z["fmt"]), str(z["token"])
        except (OSError, ValueError, KeyError, zipfile.BadZipFile):
            _drop(e)
            continue
        os.utime(e)  # the newest used: kept longest
        return _select(e, token, recs, scale, offset, fmt, pts, band, key)
    recs, scale, offset, fmt = _records(path)
    p = _points(recs, scale, offset, fmt)
    if not len(p.x):
        return near(p, pts, band)
    box = (float(p.x.min()), float(p.y.min()), float(p.x.max()), float(p.y.max()))
    wide = band + KEEP_MARGIN
    line = _within(pts, box, wide)
    if not len(line):
        return Points.concat([])
    k = _near_index(p.x, p.y, line, wide)
    sub = np.empty(len(k), _KEPT)
    for name in _KEPT.names:
        sub[name] = recs[name][k]
    keep.mkdir(parents=True, exist_ok=True)
    taken = {e.name for e in keep.glob(f"{path.name}.*.npz")}
    n = next(i for i in range(len(taken) + 1) if f"{path.name}.{i}.npz" not in taken)
    out = keep / f"{path.name}.{n}.npz"
    token = os.urandom(8).hex()  # ties the entry's selection (_select) to it
    tmp = out.with_suffix(".part")
    with tmp.open("wb") as f:
        np.savez(f, recs=sub, line=line, band=np.float64(wide), box=np.array(box), src=src, scale=scale,
                 offset=offset, fmt=np.int64(fmt), token=np.array(token))  # fmt: skip
    tmp.replace(out)
    for old in sorted(keep.glob(f"{path.name}.*.npz"), key=lambda f: -f.stat().st_mtime)[KEEP_MAX:]:
        _drop(old)
    return _select(out, token, sub, scale, offset, fmt, pts, band, key)


def _select(
    entry: Path, token: str, recs: np.ndarray, scale, offset, fmt: int, pts: np.ndarray, band: float, key: str
) -> Points:
    """near(_points(recs), pts, band) for a kept entry's records. Which of them that keeps is kept beside the entry
    (<entry>.sel: the entry's token, the read's key, one bit a record), so a read with the same line and band as the
    last (most builds: the line unchanged) takes them without measuring a point: the same function of the same input."""
    side = entry.with_suffix(".sel")
    try:
        with np.load(side) as s:
            if str(s["token"]) == token and str(s["key"]) == key:
                return _points(recs[np.unpackbits(s["mask"], count=len(recs)).astype(bool)], scale, offset, fmt)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        pass
    p = _points(recs, scale, offset, fmt)
    k = _near_index(p.x, p.y, pts, band) if len(p.x) and len(pts) else np.empty(0, np.int64)
    mask = np.zeros(len(recs), bool)
    mask[k] = True
    tmp = side.with_name(side.name + ".part")
    with tmp.open("wb") as f:
        np.savez(f, token=np.array(token), key=np.array(key), mask=np.packbits(mask))
    tmp.replace(side)
    return Points(p.x[k], p.y[k], p.z[k], p.intensity[k], p.classification[k], p.last_return[k])


def _drop(entry: Path) -> None:
    """A kept entry and its selection."""
    entry.unlink(missing_ok=True)
    entry.with_suffix(".sel").unlink(missing_ok=True)


def download(url: str, out: Path, *, user_agent: str, timeout: float = 900) -> Path:
    """url into out once, through out.part; a .part left by a download cut short is carried on from where it stopped
    (an HTTP Range request) when the server allows it, else started again."""
    if out.exists():
        return out
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(out.suffix + ".part")
    have = tmp.stat().st_size if tmp.exists() else 0
    headers = {"User-Agent": user_agent}
    if have:
        headers["Range"] = f"bytes={have}-"
    with requests.get(url, headers=headers, timeout=timeout, stream=True) as r:
        if have and r.status_code == 416:  # the .part is already whole
            tmp.replace(out)
            return out
        r.raise_for_status()
        resumed = have and r.status_code == 206
        if have and not resumed:
            print(f"  {out.name}: the server does not resume; downloading again", flush=True)
        elif resumed:
            print(f"  {out.name}: carrying on from {have / 1e6:.0f} MB", flush=True)
        with tmp.open("ab" if resumed else "wb") as f:
            for block in r.iter_content(1 << 20):
                f.write(block)
    tmp.replace(out)
    return out
