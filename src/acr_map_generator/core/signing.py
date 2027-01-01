"""The author's key and the signature every stage pack has (docs/acrmgpack.md, "Signature").

The key is Ed25519, one for all the packs, in the work folder beside Projects (.keys/author.pem), with a password when its
owner gave one: asked for once while the app runs. It goes nowhere but into the backup its owner saves, which is the
same file with the same password. Its public half is beside it (author.pub), so the key can be named while it is locked. A signature shows that two packs are by the same key:
whoever has the key can sign as its owner, and without it no pack of theirs can be updated under it."""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from cryptography.exceptions import InvalidSignature, UnsupportedAlgorithm
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from . import paths

FOLDER = ".keys"  # in the work folder
WARNING = "DO NOT SHARE.txt"  # beside the key, for whoever opens the folder
WARNING_TEXT = """Never share this folder, or any file in it, with anyone.
No comparta nunca esta carpeta ni sus archivos con nadie.
이 폴더와 안의 파일을 절대 다른 사람과 공유하지 마세요.

author.pem is your private key: ACR Map Generator signs your stage packs with it. Whoever has it can publish packs as
you. Do not upload it, send it or put it in a bug report; nobody needs it to install your packs or to help you.
Without it you cannot update your packs: keep a backup off this PC (Settings, Author's key).
"""
SCHEMA, VERSION, ALGORITHM = "acrmg/signature", 1, "ed25519"
PACK = b"acrmg-pack-v1\n"  # before what is signed: a signature made for something else never counts as a pack's
HUB_KEY = b"acrmg-hub-key-v1\n"  # that the key belongs to an account on the hub
SIG_MAX = 64 * 1024  # bytes of a pack.sig


class SigningError(ValueError):
    pass


class PasswordNeeded(SigningError):
    """The key file has a password, and none or a wrong one was given."""


# --- the key ---

_password = ""  # of the author's key, as given while the app runs; never written anywhere


def key_path() -> Path:
    from . import stage

    return stage.PROJECTS_DIR.parent / FOLDER / "author.pem"


def has_key() -> bool:
    return key_path().is_file()


def _public_path() -> Path:
    return key_path().with_suffix(".pub")


def _read(path: Path, password: str = "") -> Ed25519PrivateKey:
    try:
        data = path.read_bytes()
    except OSError as e:
        raise SigningError(f"{path} cannot be read: {e}") from None
    try:
        key = serialization.load_pem_private_key(data, password.encode("utf-8") if password else None)
    except TypeError:  # it has a password and none was given, or the other way round
        if password:
            return _read(path)
        raise PasswordNeeded(f"{path.name} has a password") from None
    except (ValueError, UnsupportedAlgorithm):
        if password:
            raise PasswordNeeded(f"{path.name}: the password is wrong, or the file is damaged") from None
        raise SigningError(f"{path} is not a key file") from None
    if not isinstance(key, Ed25519PrivateKey):
        raise SigningError(f"{path} is not a key of this app")
    return key


def _pem(key: Ed25519PrivateKey, password: str = "") -> bytes:
    how = serialization.BestAvailableEncryption(password.encode("utf-8")) if password else serialization.NoEncryption()
    return key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, how)


def _write_new(path: Path, data: bytes) -> None:
    """A key file written whole to the disk, for its owner only (Windows: the app data folder's own rights). Never over
    one that is there: FileExistsError. One that could not be written whole (a full disk) does not stay."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
    except OSError:
        path.unlink(missing_ok=True)
        raise


def _own() -> Ed25519PrivateKey:
    """The author's key. PasswordNeeded: unlock() first."""
    try:
        return _read(key_path(), _password)
    except PasswordNeeded:
        raise PasswordNeeded("the author's key has a password") from None


def _remember(public: bytes) -> None:
    """Which key is the author's, in the settings: a key that is not in its folder one day is then missed (missing)."""
    s, text = paths.load_settings(), base64.b64encode(public).decode("ascii")
    if s.get("author_key") != text:
        s["author_key"] = text
        paths.save_settings(s)


def missing() -> str | None:
    """The public key of the author's key when it was here and is not any more (another drive, a folder moved by hand)."""
    return None if has_key() else paths.load_settings().get("author_key")


def _put(key: Ed25519PrivateKey, password: str) -> None:
    global _password
    _write_new(key_path(), _pem(key, password))
    _password = password
    _public_path().write_bytes(base64.b64encode(_public(key)))
    key_path().with_name(WARNING).write_text(WARNING_TEXT, encoding="utf-8")
    _remember(_public(key))


def ensure_key(password: str = "", another: bool = False) -> bool:
    """Make the author's key when there is none, with a password when one is given; True when it was made now. One that
    is there but cannot be read is an error, never replaced (PasswordNeeded: it is locked), and so is one that was here
    and is gone, unless `another` is wanted in its place."""
    if has_key():
        _remember(_public(_own()))
        return False
    if missing() and not another:
        raise SigningError(
            f"your key {fingerprint(missing())} is not in {key_path().parent} any more: put it back there, or use its "
            "backup or make another key in Settings"
        )
    try:
        _put(Ed25519PrivateKey.generate(), password)
    except FileExistsError:  # another window of the app was quicker
        return False
    return True


def locked() -> bool:
    """Whether the author's key has a password that was not given yet."""
    try:
        if has_key():
            _own()
    except PasswordNeeded:
        return True
    return False


def unlock(password: str) -> None:
    """Take the key's password for as long as the app runs. PasswordNeeded: it is a wrong one."""
    global _password
    key = _read(key_path(), password)
    _password = password
    _public_path().write_bytes(base64.b64encode(_public(key)))


def _public(key: Ed25519PrivateKey | Ed25519PublicKey) -> bytes:
    pub = key.public_key() if isinstance(key, Ed25519PrivateKey) else key
    return pub.public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)


def public_key() -> str:
    """The author's public key, base64, as in pack.sig; of a locked key, as written beside it."""
    try:
        return base64.b64encode(_public(_own())).decode("ascii")
    except PasswordNeeded:
        try:
            text = _public_path().read_text(encoding="ascii").strip()
            if len(base64.b64decode(text, validate=True)) == 32:
                return text
        except (OSError, ValueError):
            pass
        raise


def fingerprint(public: str) -> str:
    """A public key short enough to compare by eye: "3f2a 91c0 7be4 d118", the start of its SHA-256."""
    h = hashlib.sha256(base64.b64decode(public)).hexdigest()[:16]
    return " ".join(h[i : i + 4] for i in range(0, 16, 4))


def copy_keys(old_work: Path, new_work: Path) -> list[tuple[Path, Path]]:
    """The keys of a work folder copied into another one (core/relocate.py): [(old, new)]. None when that one has the
    author's key of its own: it is the one used there, and nothing is written over it."""
    src, dst = Path(old_work) / FOLDER, Path(new_work) / FOLDER
    if not src.is_dir() or (dst / "author.pem").exists():
        return []
    done = []
    try:
        for p in sorted(src.iterdir()):
            if p.is_file() and not (dst / p.name).exists():
                _write_new(dst / p.name, p.read_bytes())
                done.append((p, dst / p.name))
    except OSError:
        for _, p in done:
            p.unlink(missing_ok=True)
        raise
    return done


# --- its backup ---


def backup(dst: Path) -> Path:
    """The key's file as it is, with its password when it has one, where its owner keeps it; the app then knows it is
    backed up."""
    dst, data = Path(dst), key_path().read_bytes()
    if dst.resolve() == key_path().resolve():
        raise SigningError("that is the key itself: save the backup somewhere else")
    public = public_key()
    tmp = dst.with_name(dst.name + ".part")
    tmp.unlink(missing_ok=True)
    _write_new(tmp, data)
    if tmp.read_bytes() != data:
        tmp.unlink()
        raise SigningError(f"{dst} was not written properly: save the backup somewhere else")
    tmp.replace(dst)
    s = paths.load_settings()
    s["key_backup"] = public
    paths.save_settings(s)
    return dst


def backed_up() -> bool:
    """Whether a backup of this very key was saved."""
    return has_key() and paths.load_settings().get("key_backup") == public_key()


def restore(src: Path, password: str = "") -> bool:
    """The key of a backup file as this PC's, with the file's password; False when it is this PC's already and can be
    used. Another one that was here, or the same one damaged or locked with another password, is kept beside it
    (author-<date>.pem), never lost. PasswordNeeded: ask for the password, then again."""
    try:
        key, password = _read(Path(src)), ""  # it has none, whatever was given
    except PasswordNeeded:
        key = _read(Path(src), password)
    here = key_path()
    if has_key():
        for own in (_password, password):  # the backup's: this PC's may only not have been asked for yet
            try:
                if _public(_read(here, own)) == _public(key):
                    unlock(own)
                    return False
            except SigningError:
                pass  # damaged, or its password is not known: that is what the backup is for
        here.rename(here.with_name(f"author-{datetime.now(UTC):%Y%m%d-%H%M%S-%f}.pem"))
    _put(key, password)
    s = paths.load_settings()
    s["key_backup"] = public_key()
    paths.save_settings(s)
    return True


def replace(password: str = "") -> None:
    """Another key in place of this PC's: of one that was stolen. The old one is kept beside it, as restore() does."""
    here = key_path()
    if has_key():
        here.rename(here.with_name(f"author-{datetime.now(UTC):%Y%m%d-%H%M%S-%f}.pem"))
    _put(Ed25519PrivateKey.generate(), password)


# --- the account on the hub ---


def sign_account(site: str, handle: str) -> dict:
    """{"public_key", "signature"}, base64: that the author's key is this account's on this site. What is signed is made
    here, never taken from the site."""
    if not all(x.isascii() and x.isprintable() and x and " " not in x for x in (site, handle)):
        raise SigningError("this account's name cannot be signed")
    key = _own()
    signature = key.sign(HUB_KEY + f"{site}\n{handle}\n".encode("ascii"))
    return {
        "public_key": base64.b64encode(_public(key)).decode("ascii"),
        "signature": base64.b64encode(signature).decode("ascii"),
    }


# --- a pack's signature ---


def sign_pack(pack_json: bytes) -> bytes:
    """The pack.sig of these exact bytes of pack.json, by the author's key."""
    key = _own()
    doc = {
        "schema": SCHEMA,
        "version": VERSION,
        "algorithm": ALGORITHM,
        "public_key": base64.b64encode(_public(key)).decode("ascii"),
        "signature": base64.b64encode(key.sign(PACK + pack_json)).decode("ascii"),
    }
    return (json.dumps(doc, indent=1) + "\n").encode("ascii")


def _bytes(doc: dict, name: str, size: int) -> bytes:
    text = doc.get(name)
    try:
        raw = base64.b64decode(text, validate=True) if isinstance(text, str) else b""
    except (binascii.Error, ValueError):
        raw = b""
    if len(raw) != size or base64.b64encode(raw).decode("ascii") != text:
        raise SigningError(f"the file's signature is damaged ({name})")
    return raw


def check_pack(pack_sig: bytes, pack_json: bytes) -> str:
    """The public key that signed this pack.json. SigningError, with a reason for a player, when it is not signed right."""
    if len(pack_sig) > SIG_MAX:
        raise SigningError("the file's signature is damaged (too long)")
    try:
        doc = json.loads(pack_sig.decode("utf-8"))
    except (ValueError, RecursionError):
        doc = None
    if not isinstance(doc, dict) or doc.get("schema") != SCHEMA:
        raise SigningError("the file's signature is damaged")
    if type(doc.get("version")) is not int or doc["version"] != VERSION or doc.get("algorithm") != ALGORITHM:
        raise SigningError("the file is signed in a way this version does not know: made with a newer app")
    public, signature = _bytes(doc, "public_key", 32), _bytes(doc, "signature", 64)
    try:
        Ed25519PublicKey.from_public_bytes(public).verify(signature, PACK + pack_json)
    except (InvalidSignature, ValueError):
        raise SigningError("the file was changed after its author signed it") from None
    return doc["public_key"]
