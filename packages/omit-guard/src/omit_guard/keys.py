import ctypes
import hashlib
import os
import secrets
import time
from ctypes import wintypes
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from .errors import GuardError

_DPAPI, _KEYRING, _RAW = b"D", b"K", b"R"
_RAW_FORMAT = serialization.Encoding.Raw, serialization.PublicFormat.Raw
_SERVICE, _WRAP_USER = "omit-guard", "master-wrap"


class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(name: str, data: bytes) -> bytes:
    crypt32 = ctypes.WinDLL("crypt32")
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    buf = ctypes.create_string_buffer(data, len(data))
    src = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    ui_forbidden = 0x1
    if not getattr(crypt32, name)(ctypes.byref(src), None, None, None, None, ui_forbidden, ctypes.byref(out)):
        raise ValueError("dpapi failed")
    try:
        return ctypes.string_at(ctypes.cast(out.pbData, ctypes.c_void_p), out.cbData)
    finally:
        kernel32.LocalFree(ctypes.cast(out.pbData, ctypes.c_void_p))


def _keyring_wrap_key() -> bytes | None:
    try:
        import keyring

        got = keyring.get_password(_SERVICE, _WRAP_USER)
        if got is None:
            got = secrets.token_hex(32)
            keyring.set_password(_SERVICE, _WRAP_USER, got)
        return bytes.fromhex(got)
    except Exception:
        return None


def _use_dpapi() -> bool:
    return os.name == "nt"


def seal_master(raw: bytes) -> bytes:
    if _use_dpapi():
        return _DPAPI + _dpapi("CryptProtectData", raw)
    wrap = _keyring_wrap_key()
    if wrap is not None:
        nonce = os.urandom(12)
        return _KEYRING + nonce + AESGCM(wrap).encrypt(nonce, raw, None)
    return _RAW + raw


def unseal_master(blob: bytes) -> bytes:
    tag, body = blob[:1], blob[1:]
    if tag == _DPAPI:
        return _dpapi("CryptUnprotectData", body)
    if tag == _KEYRING:
        wrap = _keyring_wrap_key()
        if wrap is None:
            raise ValueError("master key unavailable")
        try:
            return AESGCM(wrap).decrypt(body[:12], body[12:], None)
        except InvalidTag:
            raise ValueError("master key unavailable") from None
    if tag == _RAW:
        return body
    raise ValueError("unknown master format")


def _create_lock(lock: Path) -> None:
    fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    try:
        os.write(fd, secrets.token_bytes(16))
    finally:
        os.close(fd)


def _lock_id(lock: Path) -> tuple[int, int, bytes] | None:
    # inode and mtime tick can both repeat on Linux, only the token is unique
    try:
        st = lock.stat()
        return st.st_mtime_ns, st.st_ino, lock.read_bytes()
    except OSError:
        return None


def _stale(mtime_ns: int) -> bool:
    return time.time() - mtime_ns / 1e9 > 30


def _old(lock: Path) -> bool:
    try:
        return _stale(lock.stat().st_mtime_ns)
    except OSError:
        return False


def _steal(lock: Path, seen: tuple[int, int, bytes]) -> None:
    aside = lock.with_name(f"master.lock.{secrets.token_hex(8)}.stale")
    try:
        os.rename(lock, aside)
    except OSError:
        return
    if _lock_id(aside) == seen:
        aside.unlink(missing_ok=True)
        return
    try:
        os.rename(aside, lock)
    except OSError:
        aside.unlink(missing_ok=True)


def _locked_create(directory: Path, path: Path) -> None:
    lock = directory / "master.lock"
    deadline = time.monotonic() + 10
    while True:
        try:
            _create_lock(lock)
            break
        except (FileExistsError, PermissionError):
            # Windows reports a delete-pending lock as access denied, not exists
            # read only an old lock: on Windows an open reader blocks the holder's unlink
            seen = _lock_id(lock) if _old(lock) else None
            if seen and _stale(seen[0]):
                _steal(lock, seen)
                continue
            if time.monotonic() > deadline:
                raise GuardError("GUARD_STORE_BUSY") from None
            time.sleep(0.02)
    try:
        if path.exists():
            return
        tmp = directory / f".master.{secrets.token_hex(8)}.tmp"
        fd = os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(seal_master(secrets.token_bytes(32)))
            try:
                os.link(tmp, path)
            except FileExistsError:
                pass
        finally:
            tmp.unlink(missing_ok=True)
    finally:
        lock.unlink(missing_ok=True)


def load_or_create_master(directory: Path) -> bytes:
    path = directory / "master.key"
    if not path.exists():
        _locked_create(directory, path)
    return unseal_master(path.read_bytes())


def derive_session_keys(master: bytes, session_key: str) -> tuple[bytes, bytes]:
    okm = HKDF(hashes.SHA256(), 64, None, b"omit-guard-session:" + session_key.encode()).derive(master)
    return okm[:32], okm[32:]


def _scrypt(passphrase: str, salt: bytes) -> bytes:
    return hashlib.scrypt(passphrase.encode(), salt=salt, n=2**17, r=8, p=1, maxmem=256 * 1024 * 1024, dklen=32)


def wrap_private(priv: bytes, passphrase: str, salt: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(_scrypt(passphrase, salt)).encrypt(nonce, priv, None)


def unwrap_private(blob: bytes, passphrase: str, salt: bytes) -> bytes:
    try:
        return AESGCM(_scrypt(passphrase, salt)).decrypt(blob[:12], blob[12:], None)
    except InvalidTag:
        raise ValueError("wrong passphrase") from None


def gen_x25519() -> tuple[bytes, bytes]:
    priv = X25519PrivateKey.generate()
    return (
        priv.private_bytes(serialization.Encoding.Raw, serialization.PrivateFormat.Raw, serialization.NoEncryption()),
        priv.public_key().public_bytes(*_RAW_FORMAT),
    )


def _seal_key(shared: bytes, eph_pub: bytes, pub: bytes) -> bytes:
    return HKDF(hashes.SHA256(), 32, eph_pub + pub, b"omit-guard-seal").derive(shared)


def seal_to_public(pub: bytes, plaintext: bytes, aad: bytes | None = None) -> bytes:
    eph = X25519PrivateKey.generate()
    eph_pub = eph.public_key().public_bytes(*_RAW_FORMAT)
    key = _seal_key(eph.exchange(X25519PublicKey.from_public_bytes(pub)), eph_pub, pub)
    nonce = os.urandom(12)
    return eph_pub + nonce + AESGCM(key).encrypt(nonce, plaintext, aad)


def open_sealed(priv: bytes, sealed: bytes, aad: bytes | None = None) -> bytes:
    private = X25519PrivateKey.from_private_bytes(priv)
    eph_pub, nonce, ct = sealed[:32], sealed[32:44], sealed[44:]
    key = _seal_key(private.exchange(X25519PublicKey.from_public_bytes(eph_pub)), eph_pub,
                    private.public_key().public_bytes(*_RAW_FORMAT))
    try:
        return AESGCM(key).decrypt(nonce, ct, aad)
    except InvalidTag:
        raise ValueError("cannot open") from None
