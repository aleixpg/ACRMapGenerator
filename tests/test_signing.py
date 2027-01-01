"""The author's key, its backup and a stage pack's signature (core/signing.py)."""

import base64
import json

import pytest

from acr_map_generator.core import signing

PACK = b'{"schema": "acrmg/pack"}'


@pytest.fixture(autouse=True)
def _no_password(monkeypatch):
    monkeypatch.setattr(signing, "_password", "")


@pytest.fixture
def key():
    assert signing.ensure_key()
    return signing.public_key()


def _changed(sig: bytes, **keys) -> bytes:
    return json.dumps({**json.loads(sig), **keys}).encode()


def test_the_key_is_made_once(key):
    assert not signing.ensure_key() and signing.public_key() == key
    assert "Never share" in signing.key_path().with_name(signing.WARNING).read_text(encoding="utf-8")
    assert len(base64.b64decode(key)) == 32 and len(signing.fingerprint(key)) == 19


def test_a_damaged_key_is_never_replaced(key):
    signing.key_path().write_text("x", encoding="utf-8")
    with pytest.raises(signing.SigningError):
        signing.ensure_key()
    assert signing.key_path().read_text(encoding="utf-8") == "x"


def test_a_signature_is_of_these_bytes_only(key):
    sig = signing.sign_pack(PACK)
    assert signing.check_pack(sig, PACK) == key
    with pytest.raises(signing.SigningError, match="changed"):
        signing.check_pack(sig, PACK + b" ")


def test_the_signature_is_plain_ed25519_over_the_purpose_and_the_bytes(key):
    """As docs/acrmgpack.md has it, checked without the module's own constants: another program must agree."""
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    d = json.loads(signing.sign_pack(PACK))
    assert set(d) == {"schema", "version", "algorithm", "public_key", "signature"}
    pub = Ed25519PublicKey.from_public_bytes(base64.b64decode(d["public_key"]))
    pub.verify(base64.b64decode(d["signature"]), b"acrmg-pack-v1\x0a" + PACK)


def test_a_signature_for_another_purpose_is_not_a_packs(key):
    k = signing._read(signing.key_path())
    for signed in (PACK, b"acrmg-hub-key-v1\n" + PACK):
        other = base64.b64encode(k.sign(signed)).decode()
        with pytest.raises(signing.SigningError):
            signing.check_pack(_changed(signing.sign_pack(PACK), signature=other), PACK)


@pytest.mark.parametrize(
    "change, says",
    [
        ({"version": 2}, "newer"),
        ({"version": True}, "newer"),
        ({"algorithm": "rsa"}, "newer"),
        ({"schema": "x"}, "damaged"),
        ({"public_key": "AAAA"}, "damaged"),
        ({"public_key": None}, "damaged"),
        ({"signature": "*" * 88}, "damaged"),
    ],
)
def test_a_wrong_signature_file_is_refused_with_the_reason(key, change, says):
    with pytest.raises(signing.SigningError, match=says):
        signing.check_pack(_changed(signing.sign_pack(PACK), **change), PACK)


@pytest.mark.parametrize("sig", [b"", b"\xff", b"[]", b"[" * 100_000, b" " * 70_000])
def test_what_is_no_signature_file_is_refused(sig):
    with pytest.raises(signing.SigningError):
        signing.check_pack(sig, PACK)


@pytest.mark.parametrize("password", ["", "비밀 word"])
def test_the_backup_gives_the_key_back(key, tmp_path, password):
    signing.key_path().unlink()
    signing.ensure_key(password, another=True)
    key = signing.public_key()
    assert not signing.backed_up()
    f = signing.backup(tmp_path / "key.pem")
    assert f.read_bytes() == signing.key_path().read_bytes()
    assert signing.backed_up() and not signing.restore(f, password)
    signing.key_path().unlink()
    if password:
        for wrong in ("", "other"):
            with pytest.raises(signing.PasswordNeeded):
                signing.restore(f, wrong)
        assert not signing.has_key()
    assert signing.restore(f, password) and signing.public_key() == key and signing.backed_up()


def test_a_key_with_a_password_is_asked_for_once(monkeypatch, tmp_path):
    monkeypatch.setattr(signing, "_password", "")
    signing.ensure_key("비밀 word")
    key = signing.public_key()
    assert b"ENCRYPTED" in signing.key_path().read_bytes() and not signing.locked()
    monkeypatch.setattr(signing, "_password", "")  # the app started again
    assert signing.locked() and signing.public_key() == key  # named while it is locked, and backed up
    signing.backup(tmp_path / "key.pem")
    for call in (lambda: signing.sign_pack(PACK), signing.ensure_key, lambda: signing.unlock("other")):
        with pytest.raises(signing.PasswordNeeded):
            call()
    signing.unlock("비밀 word")
    assert not signing.locked() and signing.check_pack(signing.sign_pack(PACK), PACK) == key


def test_a_locked_key_without_its_public_half(monkeypatch):
    from acr_map_generator.export.stage_pack import key_state

    signing.ensure_key("a")
    signing.key_path().with_suffix(".pub").unlink()
    monkeypatch.setattr(signing, "_password", "")
    k = key_state()
    assert (k["fingerprint"], k["locked"], k["missing"], k["error"]) == (None, True, None, None)
    signing.unlock("a")
    monkeypatch.setattr(signing, "_password", "")
    assert key_state()["fingerprint"]


def test_restoring_keeps_the_key_that_was_here(key, tmp_path):
    f = signing.backup(tmp_path / "key.pem")
    signing.key_path().unlink()
    with pytest.raises(signing.SigningError, match="not in"):  # it is missed, not replaced
        signing.ensure_key()
    assert signing.missing() == key and not signing.has_key()
    signing.ensure_key(another=True)
    other = signing.public_key()
    assert not signing.backed_up()  # the backup is of the first one
    assert signing.restore(f) and signing.public_key() == key
    kept = list(signing.key_path().parent.glob("author-*.pem"))
    assert len(kept) == 1 and signing._public(signing._read(kept[0])) == base64.b64decode(other)


@pytest.mark.parametrize("mode", ["move", "copy"])
def test_the_key_goes_with_the_work_folder(key, tmp_path, mode):
    from conftest import make_project

    from acr_map_generator.core import relocate

    make_project(tmp_path / "projects" / "x")
    old = signing.key_path()
    assert old == tmp_path / ".keys" / "author.pem"
    relocate.change_work_dir(str(tmp_path / "new"), mode)
    assert signing.key_path() == tmp_path / "new" / ".keys" / "author.pem" and signing.public_key() == key
    assert old.exists() == (mode == "copy") and old.parent.exists() == (mode == "copy")


def test_a_work_folder_with_a_key_keeps_it(key, tmp_path, monkeypatch):
    from acr_map_generator.core import relocate

    old = signing.key_path()
    kept = old.read_bytes()
    there = tmp_path / "new" / ".keys" / "author.pem"
    signing._write_new(there, signing._pem(signing.Ed25519PrivateKey.generate()))
    its = there.read_bytes()
    assert "key of its own" in relocate.change_work_dir(str(tmp_path / "new"))["notes"][0]
    assert there.read_bytes() == its and old.read_bytes() == kept and signing.public_key() != key


def test_a_failed_move_leaves_the_key(key, tmp_path, monkeypatch):
    from conftest import make_project

    from acr_map_generator.core import relocate

    make_project(tmp_path / "projects" / "x")

    def fails(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(relocate, "transfer", fails)
    with pytest.raises(OSError):
        relocate.change_work_dir(str(tmp_path / "new"), "move")
    assert signing.public_key() == key and not (tmp_path / "new" / ".keys" / "author.pem").exists()


def test_a_key_of_another_kind_is_refused(tmp_path):
    from cryptography.hazmat.primitives import serialization as s
    from cryptography.hazmat.primitives.asymmetric import ec

    f = tmp_path / "ec.pem"
    f.write_bytes(
        ec.generate_private_key(ec.SECP256R1()).private_bytes(s.Encoding.PEM, s.PrivateFormat.PKCS8, s.NoEncryption())
    )
    with pytest.raises(signing.SigningError):
        signing.restore(f)
    assert not signing.has_key()


def test_a_key_not_written_whole_does_not_stay(monkeypatch):
    def full(fd):
        raise OSError(28, "No space left on device")

    with monkeypatch.context() as m:
        m.setattr(signing.os, "fsync", full)
        with pytest.raises(OSError):
            signing.ensure_key()
    assert not signing.has_key() and signing.ensure_key() and signing.public_key()


@pytest.mark.parametrize("damaged", [False, True])
def test_the_backup_replaces_the_same_key_that_cannot_be_used(key, tmp_path, monkeypatch, damaged):
    """Locked with a forgotten password, or damaged inside: author.pub beside it still names it as the same key."""
    f = signing.backup(tmp_path / "key.pem")
    pem = signing._pem(signing._own(), "forgotten")
    if damaged:
        lines = pem.splitlines(keepends=True)
        pem = b"".join([*lines[:-2], b"AAAA" + lines[-2][4:], lines[-1]])
    signing.key_path().write_bytes(pem)
    assert signing.locked() and signing.public_key() == key
    assert signing.restore(f) and not signing.locked()
    assert signing.check_pack(signing.sign_pack(PACK), PACK) == key
    (kept,) = signing.key_path().parent.glob("author-*.pem")
    assert kept.read_bytes() == pem


def test_the_backup_of_a_key_not_unlocked_yet_unlocks_it(monkeypatch, tmp_path):
    signing.ensure_key("a")
    f = signing.backup(tmp_path / "key.pem")
    monkeypatch.setattr(signing, "_password", "")  # the app started again
    assert not signing.restore(f, "a") and not signing.locked()
    assert not list(signing.key_path().parent.glob("author-*.pem"))
