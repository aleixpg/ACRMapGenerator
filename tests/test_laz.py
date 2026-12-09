"""core/laz.py: reading a LAZ file (all cores, or in batches), the points near a line, a resumed download."""

import io
import struct

import lazrs
import numpy as np
import pytest

from acr_map_generator.core import laz
from acr_map_generator.core.copc import Points


def _write_laz(path, x, y, z, intensity, cls, returns):
    """A LAS 1.4 point format 6 file, LASzip-compressed (30-byte records)."""
    n = len(x)
    rec = np.zeros(n, dtype=np.dtype({"names": ["X", "Y", "Z", "I", "R", "F", "C"],
                                      "formats": ["<i4", "<i4", "<i4", "<u2", "u1", "u1", "u1"],
                                      "offsets": [0, 4, 8, 12, 14, 15, 16], "itemsize": 30}))  # fmt: skip
    scale, off = 0.01, (1000.0, 2000.0, 0.0)
    rec["X"], rec["Y"], rec["Z"] = ((x - off[0]) / scale), ((y - off[1]) / scale), ((z - off[2]) / scale)
    rec["I"], rec["R"], rec["C"] = intensity, returns, cls
    vlr = lazrs.LazVlr.new_for_compression(6, 0)
    vdata = vlr.record_data()
    head = bytearray(375)
    head[0:4] = b"LASF"
    head[24], head[25] = 1, 4
    data_off = 375 + 54 + len(vdata)
    struct.pack_into("<HII", head, 94, 375, data_off, 1)
    head[104] = 6 | 0x80
    struct.pack_into("<H", head, 105, 30)
    struct.pack_into("<3d", head, 131, scale, scale, scale)
    struct.pack_into("<3d", head, 155, *off)
    struct.pack_into("<Q", head, 247, n)
    v = bytearray(54)
    v[2:18] = b"laszip encoded".ljust(16, b"\0")
    struct.pack_into("<HH", v, 18, 22204, len(vdata))
    out = io.BytesIO()
    out.write(bytes(head) + bytes(v) + bytes(vdata))
    comp = lazrs.LasZipCompressor(out, vlr)
    comp.compress_many(rec.tobytes())
    comp.done()
    path.write_bytes(out.getvalue())


def test_read_all_cores_as_in_batches(tmp_path, monkeypatch):
    rng = np.random.default_rng(1)
    n = 120_000  # more than one chunk and one batch
    x, y, z = rng.uniform(1000, 1100, n), rng.uniform(2000, 2100, n), rng.uniform(0, 50, n)
    cls = rng.choice([2, 3, 5, 6], n).astype(np.uint8)
    ret = rng.integers(1, 3, n).astype(np.uint8)
    returns = (ret | (2 << 4)).astype(np.uint8)  # return ret of 2
    f = tmp_path / "t.laz"
    _write_laz(f, x, y, z, rng.integers(0, 4000, n), cls, returns)
    calls = []
    par = laz._decompress_parallel
    monkeypatch.setattr(laz, "_decompress_parallel", lambda *a: calls.append(par(*a)))
    p = laz.read(f)
    assert calls  # read on all cores, not fallen back
    monkeypatch.setattr(laz, "_decompress_parallel", lambda *a: (_ for _ in ()).throw(RuntimeError("no")))
    q = laz.read(f)  # the serial path
    for k in ("x", "y", "z", "intensity", "classification", "last_return"):
        assert np.array_equal(getattr(p, k), getattr(q, k)), k
    assert np.allclose(p.x, x, atol=0.006) and np.array_equal(p.classification, cls)
    assert np.array_equal(p.last_return, ret == 2)


def test_near_keeps_what_the_distance_keeps():
    from scipy.spatial import cKDTree

    rng = np.random.default_rng(2)
    n = 200_000
    p = Points(rng.uniform(0, 1000, n), rng.uniform(0, 1000, n), rng.uniform(0, 9, n), np.zeros(n, np.uint16),
               np.full(n, 2, np.uint8), np.ones(n, bool))  # fmt: skip
    t = np.linspace(0, 1, 400)
    line = np.column_stack([100 + 700 * t, 300 + 250 * np.sin(6 * t)])
    for band in (3.0, 17.5, 60.0):
        d, _ = cKDTree(line).query(np.column_stack([p.x, p.y]), distance_upper_bound=band)
        got = laz.near(p, line, band)
        assert np.array_equal(np.sort(got.x), np.sort(p.x[np.isfinite(d)])), band
    assert len(laz.near(p, np.array([[5000.0, 5000.0]]), 10).x) == 0


class _Resp:
    def __init__(self, status, body):
        self.status_code, self.body = status, body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)

    def iter_content(self, n):
        yield self.body


@pytest.mark.parametrize("resumes", [True, False])
def test_download_carries_on_a_cut_short_part(tmp_path, monkeypatch, resumes):
    body = bytes(range(256)) * 40
    out = tmp_path / "tile.laz"
    out.with_suffix(".laz.part").write_bytes(body[:3000])
    seen = {}

    def get(url, headers, timeout, stream):
        seen["range"] = headers.get("Range")
        return _Resp(206, body[3000:]) if resumes else _Resp(200, body)

    monkeypatch.setattr(laz.requests, "get", get)
    assert laz.download("http://x/tile.laz", out, user_agent="t") == out
    assert seen["range"] == "bytes=3000-" and out.read_bytes() == body
    assert not out.with_suffix(".laz.part").exists()
    assert laz.download("http://x/tile.laz", out, user_agent="t") == out  # there: nothing asked
