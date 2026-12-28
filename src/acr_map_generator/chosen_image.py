"""The images a person chooses in 7 · Menu (the logo, the door banner: logo_style.py; the tile, a stage's art:
menu_pictures.py), read the same way for all of them and kept as PNG, what the builder reads. Apart from core/image.py,
which is part of the build's code (pipeline.py): a change here leaves the stages built up to date."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_SIDE = 3840  # a chosen image is kept at most this long on its longer side: more than the game's menu needs


def read(src: Path) -> Image.Image:
    """An image file a person chose, by what is in it (not its extension), as it is seen: 8-bit, turned as its EXIF
    says (a phone's photo), RGBA when it has transparency, else RGB, at most MAX_SIDE on its longer side. ValueError,
    with the file's name, for one that cannot be read."""
    try:
        with Image.open(src) as im:
            return _as_seen(im)
    except UnidentifiedImageError:
        raise ValueError(
            f"{src.name}: not an image the app can read (PNG, JPG, WebP, SVG, BMP, GIF or TIFF, whatever its name ends in)"
        ) from None
    except Image.DecompressionBombError:
        raise ValueError(f"{src.name}: too large an image, make it smaller first") from None
    except OSError as e:
        if e.errno is not None:  # the file itself (gone, no permission): the system's message has its name
            raise
        raise ValueError(f"{src.name}: a damaged or incomplete image, save or download it again") from None


def _as_seen(im: Image.Image) -> Image.Image:
    im = ImageOps.exif_transpose(im)
    if im.mode.startswith("I;16"):  # 16-bit grey: its high byte (convert would cut it off at 255, nearly all white)
        im = Image.fromarray((np.asarray(im) >> 8).astype(np.uint8))
    im = im.convert("RGBA" if im.has_transparency_data else "RGB")
    im.thumbnail((MAX_SIDE, MAX_SIDE), Image.Resampling.LANCZOS)
    return im


def save_png(im: Image.Image, dst: Path) -> Path:
    """im written as dst, a PNG, replaced once it is whole; without the colour profile of the file it came from (a
    CMYK one does not fit an RGB PNG, and the builder reads none)."""
    tmp = dst.with_name(dst.name + ".part")  # beside it: replaced on the same drive
    im.save(tmp, format="PNG", icc_profile=None)
    tmp.replace(dst)
    return dst
