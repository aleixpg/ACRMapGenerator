"""The ZIP a stage pack is (docs/acrmgpack.md, "The file"), its files compressed several at a time.

Not `zipfile`: that compresses one file after another (LZMA: about 50 s a stage). Written here is what the format allows
and no more: Deflate or LZMA, each entry's sizes in its local header, no data descriptor, one date for all (the same
files give the same bytes), ZIP64 for a pack over 4 GB."""

from __future__ import annotations

import lzma
import struct
import zlib
from collections import deque
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

STORED, DEFLATE, LZMA = 0, 8, 14
DICT = 8 << 20  # bytes of the LZMA dictionary
WORKERS = 6  # each needs about 100 MB, and the file it is at
_DATE = (1 << 5) | 1  # 1980-01-01, the first a ZIP can have
_VERSION = {STORED: 20, DEFLATE: 20, LZMA: 63}
_FLAGS = {STORED: 0, DEFLATE: 0, LZMA: 2}  # LZMA: with an end mark
_MAX32, _MAX16 = 0xFFFFFFFF, 0xFFFF


def compress(data: bytes, method: int) -> bytes:
    if method == DEFLATE:
        c = zlib.compressobj(9, zlib.DEFLATED, -15)
        return c.compress(data) + c.flush()
    f = {"id": lzma.FILTER_LZMA1, "preset": 6, "dict_size": DICT, "lc": 3, "lp": 0, "pb": 2}
    c = lzma.LZMACompressor(lzma.FORMAT_RAW, filters=[f])
    props = struct.pack("<BI", (2 * 5 + 0) * 9 + 3, DICT)
    return struct.pack("<BBH", 9, 4, len(props)) + props + c.compress(data) + c.flush()


class PackZip:
    """The entries written one after another to an open file; close() writes the directory."""

    def __init__(self, f, big: int = _MAX32):
        self.f, self.big, self.central = f, big, []  # big: from where ZIP64 is used (tests: lower)

    def add(self, name: str, method: int, crc: int, size: int, packed: bytes) -> None:
        raw = name.encode("ascii")
        at = self.f.tell()
        head = (_VERSION[method], _FLAGS[method], method, 0, _DATE, crc, len(packed), size, len(raw))
        self.f.write(struct.pack("<4s5H3L2H", b"PK\x03\x04", *head, 0) + raw)
        self.f.write(packed)
        extra = b""
        if at >= self.big:
            extra = struct.pack("<HHQ", 1, 8, at)
        need = max(head[0], 45) if extra else head[0]
        self.central.append(
            struct.pack("<4s6H3L5H2L", b"PK\x01\x02", need, need, *head[1:], len(extra), 0, 0, 0, 0,
                        _MAX32 if extra else at) + raw + extra
        )  # fmt: skip

    def close(self) -> None:
        at, n = self.f.tell(), len(self.central)
        for c in self.central:
            self.f.write(c)
        end = self.f.tell()
        if at >= self.big or end - at >= self.big or n >= _MAX16:
            self.f.write(struct.pack("<4sQ2H2L4Q", b"PK\x06\x06", 44, 45, 45, 0, 0, n, n, end - at, at))
            self.f.write(struct.pack("<4sLQL", b"PK\x06\x07", 0, end, 1))
        few = min(n, _MAX16)
        size, start = (_MAX32 if v >= self.big else v for v in (end - at, at))
        self.f.write(struct.pack("<4s4H2LH", b"PK\x05\x06", 0, 0, few, few, size, start, 0))


def write(
    f,
    entries: Iterable[tuple[str, int, Path | bytes]],
    check: Callable[[str, bytes], None] = lambda name, data: None,
    done: Callable[[str, int], None] = lambda name, size: None,
    big: int = _MAX32,
    seal: Callable[[str, bytes], bytes | None] = lambda name, packed: None,
) -> None:
    """Write (name, method, its file or bytes) in this order to the open file f. check(name, data) sees each file as it
    is read (in a thread; it may raise), done(name, size) is called after each is written (here; it may raise).
    seal(name, its compressed bytes): those to store in their place, None for a file left as it is."""

    def make(name: str, method: int, src: Path | bytes):
        data = src if isinstance(src, bytes) else src.read_bytes()
        check(name, data)
        packed = compress(data, method)
        sealed = seal(name, packed)
        if sealed is not None:
            return (name, STORED, zlib.crc32(sealed), len(sealed), sealed), len(data)
        return (name, method, zlib.crc32(data), len(data), packed), len(data)

    z = PackZip(f, big)
    todo = iter(entries)
    running: deque = deque()
    with ThreadPoolExecutor(WORKERS) as pool:
        try:
            while True:
                while len(running) < WORKERS + 2 and (e := next(todo, None)) is not None:
                    running.append(pool.submit(make, *e))
                if not running:
                    break
                entry, size = running.popleft().result()
                z.add(*entry)
                done(entry[0], size)
        except BaseException:
            for t in running:
                t.cancel()
            raise
    z.close()
