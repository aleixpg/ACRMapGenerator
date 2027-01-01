"""The Log in English, whatever language Windows is in: it goes into bug reports, which others read. Windows words a
system error in its own language ("[WinError 5] Acceso denegado"), for Python as for the builder's tools (.NET, Rust);
in_english puts the English words of the same error there. PowerShell and dotnet are told to speak English themselves
(builder/mods/common/english.ps1)."""

from __future__ import annotations

import functools
import re
import sys

# The errors whose words are looked for without their number beside them (.NET gives none): files, disks, the network.
# One with its number in the line ("[WinError 5]", "(os error 5)") is found whatever it is.
CODES = (
    *(
        2,
        3,
        4,
        5,
        6,
        8,
        14,
        15,
        17,
        19,
        20,
        21,
        23,
        25,
        29,
        31,
        32,
        33,
        39,
        50,
        53,
        55,
        59,
        64,
        65,
        67,
        80,
        82,
        87,
        110,
    ),
    *(
        111,
        112,
        121,
        122,
        123,
        126,
        127,
        145,
        161,
        170,
        183,
        193,
        206,
        216,
        225,
        234,
        267,
        303,
        305,
        362,
        380,
        383,
        389,
    ),
    *(
        426,
        483,
        740,
        995,
        998,
        1006,
        1117,
        1142,
        1167,
        1223,
        1224,
        1225,
        1231,
        1232,
        1236,
        1314,
        1326,
        1392,
        1450,
        1455,
    ),
    *(1460, 1920, 1921, 2250, 4390, 4393, 10013, 10038, 10048, 10049, 10050, 10051, 10052, 10053, 10054, 10057, 10060),
    *(10061, 10064, 10065, 11001, 11002, 11003, 11004),
)
NUMBERED = re.compile(r"\[WinError (\d+)\]|\(os error (\d+)\)")
ENGLISH = 0x0409  # en-US
SHORTEST = 8  # letters: shorter words could be part of something else


def _message(code: int, language: int) -> str:
    """Windows' words for a system error in a language (0: the user's), without the full stop; "" when it has none."""
    import ctypes

    text = ctypes.create_unicode_buffer(2048)
    from_system, no_inserts = 0x1000, 0x200
    ctypes.windll.kernel32.FormatMessageW(from_system | no_inserts, None, code, language, text, len(text), None)
    return text.value.strip().rstrip(".。").strip()


@functools.cache
def _pair(code: int) -> tuple[str, str] | None:
    """(the user's language, English) for a system error; None when they are the same or one is not there."""
    own, english = _message(code, 0), _message(code, ENGLISH)
    return (own, english) if english and len(own) >= SHORTEST and own != english else None


@functools.cache
def _known() -> tuple[re.Pattern, dict[str, str]] | None:
    """The words of CODES in the user's language, the longest first, and the English of each; None: English already."""
    words = dict(p for p in map(_pair, CODES) if p)
    if not words:
        return None
    return re.compile("|".join(re.escape(w) for w in sorted(words, key=len, reverse=True))), words


def in_english(text: str) -> str:
    """The text with Windows' system errors in English. Everything else, names and paths too, stays as it is."""
    if sys.platform != "win32" or not text:
        return text
    for m in NUMBERED.finditer(text):
        if pair := _pair(int(m[1] or m[2])):
            text = text.replace(*pair)
    if known := _known():
        pattern, words = known
        text = pattern.sub(lambda m: words[m[0]], text)
    return text
