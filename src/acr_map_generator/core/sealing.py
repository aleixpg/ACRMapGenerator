"""The seal on the stages of a pack that is not for everyone (docs/acrmgpack.md, "Sealed packs").

Each stage file is encrypted with a key made for that one export. The key goes into pack.json encrypted for the hub's
site, which alone can open it and gives it to whoever the location is for. So the pack's file is of no use by itself,
wherever it is found. What is installed from it is in the clear: this is no copy protection of the game's files."""

from __future__ import annotations

import base64
import binascii
import hashlib
import os

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hpke import AEAD, KDF, KEM, Suite

# the site's public key (X25519, base64); its private half is on the server alone. Without one no pack can be sealed
SITE_KEY = "49S8xGGDS17Fh8nad4PpR5t7KpcG28NtYiPliHKmpAs="
VARIABLE = "ACRMG_SEAL_KEY"  # another one, to try a server
KEY, NONCE, TAG = 32, 12, 16  # bytes
_SUITE = Suite(KEM.X25519, KDF.HKDF_SHA256, AEAD.AES_256_GCM)
_INFO = b"acrmg-pack-seal-v1\n"


class SealError(ValueError):
    pass


def site_key() -> str:
    """The public key packs are sealed for; "" for none."""
    return os.environ.get(VARIABLE) or SITE_KEY


def key_id(public: str) -> str:
    """Which of the site's keys: the start of its SHA-256."""
    return hashlib.sha256(_raw(public, KEY)).hexdigest()[:16]


def _raw(text: str, size: int | None = None) -> bytes:
    try:
        raw = base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError, TypeError):
        raise SealError("not a key") from None
    if size is not None and len(raw) != size:
        raise SealError("not a key")
    return raw


def _info(author: str, location: str) -> bytes:
    """What the wrapped key is bound to: the author's public key and the location's uid. Without it, someone could put
    the wrapped key of another's pack into a free one of their own, and have the site open it."""
    return _INFO + _raw(author, KEY) + location.encode("ascii")


def new_key() -> bytes:
    return AESGCM.generate_key(KEY * 8)


def wrap(key: bytes, author: str, location: str) -> dict:
    """pack.json's "sealed": the pack's key for the site alone."""
    public = site_key()
    sealed = _SUITE.encrypt(key, X25519PublicKey.from_public_bytes(_raw(public, KEY)), _info(author, location))
    return {"to": key_id(public), "key": base64.b64encode(sealed).decode("ascii")}


def unwrap(sealed: dict, private: X25519PrivateKey, author: str, location: str) -> bytes:
    """The pack's key, by the site. SealError: not sealed for this key, or taken from another pack."""
    try:
        key = _SUITE.decrypt(_raw(sealed["key"]), private, _info(author, location))
    except SealError:
        raise
    except Exception:  # noqa: BLE001 - whatever the library says of a wrong one
        raise SealError("the file's key is not one for this site and this file") from None
    if len(key) != KEY:
        raise SealError("the file's key is not one")
    return key


def seal(key: bytes, path: str, data: bytes) -> bytes:
    """A file's compressed bytes encrypted: the nonce, the ciphertext, its tag. Bound to its path in the pack."""
    nonce = os.urandom(NONCE)
    return nonce + AESGCM(key).encrypt(nonce, data, path.encode("ascii"))


def unseal(key: bytes, path: str, data: bytes) -> bytes:
    if len(key) != KEY or len(data) < NONCE + TAG:
        raise SealError(f"{path} cannot be opened")
    try:
        return AESGCM(key).decrypt(data[:NONCE], data[NONCE:], path.encode("ascii"))
    except InvalidTag:
        raise SealError(f"{path} cannot be opened with this key") from None
