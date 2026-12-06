"""Reading a whole LAZ (or LAS) file from the disk: for point cloud providers whose files have no spatial index (not
COPC), so each is downloaded whole and read here (core/copc.py reads only the chunks near a line).

LAS 1.2-1.4, point formats 0-10: x, y, z, intensity, the returns and the classification (ASPRS: 2 is ground).
"""

from __future__ import annotations

import io
import struct
from pathlib import Path

import lazrs
import numpy as np

from .copc import Points

BATCH = 50_000  # points decompressed at a time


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
        src = io.BytesIO(b)
        src.seek(data_off)
        dec = lazrs.LasZipDecompressor(src, laszip)  # in batches: decompress_points() fails on some files
        view = memoryview(raw)
        for k in range(0, n, BATCH):
            dec.decompress_many(view[k * record_len : min(n, k + BATCH) * record_len])
        data = bytes(raw)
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
