"""Reading a whole LAZ (or LAS) file from the disk: for point cloud providers whose files have no spatial index (not
COPC), so each is downloaded whole and read here (core/copc.py reads only the chunks near a line).

LAS 1.2-1.4, point formats 0-10: x, y, z, intensity, the returns and the classification (ASPRS: 2 is ground).
Decompressed on all cores and, for point formats 6-10, only those fields (a 400 MB, 28 M point ICGC tile: 1.4 s instead
of 22 s); the serial path, in batches, where that fails. Also: points near a line (`near`) and a resumable download
(`download`) for the providers that read whole files.
"""

from __future__ import annotations

import io
import struct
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
    p = np.frombuffer(data, dtype=_dtype(fmt, record_len), count=n)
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
    from scipy.spatial import cKDTree

    if not len(p.x) or not len(pts):
        return Points.concat([])
    lo, hi = pts.min(0) - band, pts.max(0) + band
    box = (p.x >= lo[0]) & (p.x <= hi[0]) & (p.y >= lo[1]) & (p.y <= hi[1])
    idx = np.flatnonzero(box)
    x, y = p.x[idx], p.y[idx]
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
    k = idx[keep]
    return Points(p.x[k], p.y[k], p.z[k], p.intensity[k], p.classification[k], p.last_return[k])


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
