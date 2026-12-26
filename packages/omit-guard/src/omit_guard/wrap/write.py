from __future__ import annotations

import ctypes
import hashlib
import os
import stat
import tempfile
from pathlib import Path

from omit_guard.wrap.errors import ConfigError
from omit_guard.wrap.types import HostConfig

CONFIG_CHANGED_TEXT = "config changed during setup, nothing written"

_DACL_SECURITY_INFORMATION = 0x00000004
_SE_FILE_OBJECT = 1
_ERROR_SUCCESS = 0


class ConfigChanged(RuntimeError):
    def __init__(self) -> None:
        super().__init__(CONFIG_CHANGED_TEXT)

    def __str__(self) -> str:
        return CONFIG_CHANGED_TEXT


def write_guarded(cfg: HostConfig, new_bytes: bytes) -> None:
    target = Path(cfg.path).resolve()
    root = Path(cfg.expected_root).resolve()
    if not target.is_relative_to(root):
        raise ConfigError("config path outside expected directory")
    try:
        data = target.read_bytes()
        mtime_ns = target.stat().st_mtime_ns
    except OSError as exc:
        raise ConfigChanged() from exc
    if hashlib.sha256(data).hexdigest() != cfg.file_sha256_before or mtime_ns != cfg.mtime_ns:
        raise ConfigChanged()
    atomic_replace(target, new_bytes, expected_sha256=cfg.file_sha256_before)


def atomic_replace(path: Path, new_bytes: bytes, *, expected_sha256: str | None = None) -> None:
    target = Path(path)
    if expected_sha256 is not None:
        try:
            data = target.read_bytes()
        except OSError as exc:
            raise ConfigChanged() from exc
        if hashlib.sha256(data).hexdigest() != expected_sha256:
            raise ConfigChanged()
    handle, name = tempfile.mkstemp(prefix=".omit-guard-", suffix=".tmp", dir=target.parent)
    tmp = Path(name)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(new_bytes)
            stream.flush()
            os.fsync(stream.fileno())
        _copy_permissions(target, tmp)
        try:
            os.replace(tmp, target)
        except PermissionError as exc:
            raise ConfigChanged() from exc
    finally:
        tmp.unlink(missing_ok=True)


def _copy_permissions(source: Path, target: Path) -> None:
    if not os.path.exists(source):
        return
    if os.name == "posix":
        os.chmod(target, stat.S_IMODE(os.stat(source).st_mode))
    elif os.name == "nt":
        _copy_dacl_windows(source, target)


def _copy_dacl_windows(source: Path, target: Path) -> None:
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi32.GetNamedSecurityInfoW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.GetNamedSecurityInfoW.restype = ctypes.c_uint32
    advapi32.SetNamedSecurityInfoW.argtypes = [
        ctypes.c_wchar_p,
        ctypes.c_uint32,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    advapi32.SetNamedSecurityInfoW.restype = ctypes.c_uint32
    descriptor = ctypes.c_void_p()
    status = advapi32.GetNamedSecurityInfoW(
        str(source),
        _SE_FILE_OBJECT,
        _DACL_SECURITY_INFORMATION,
        None,
        None,
        None,
        None,
        ctypes.byref(descriptor),
    )
    if status != _ERROR_SUCCESS:
        raise OSError(f"GetNamedSecurityInfoW failed with status {status}")
    try:
        status = advapi32.SetNamedSecurityInfoW(
            str(target),
            _SE_FILE_OBJECT,
            _DACL_SECURITY_INFORMATION,
            None,
            None,
            None,
            descriptor,
        )
    finally:
        ctypes.WinDLL("kernel32", use_last_error=True).LocalFree(descriptor)
    if status != _ERROR_SUCCESS:
        raise OSError(f"SetNamedSecurityInfoW failed with status {status}")
