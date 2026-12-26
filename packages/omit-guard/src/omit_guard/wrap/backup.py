from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
from collections.abc import Iterator, Sequence
from datetime import datetime, timezone
from pathlib import Path

from omit_guard import api
from omit_guard.wrap.errors import ConfigError
from omit_guard.wrap.types import HOST_PATTERN, BackupIndex, BackupRecord, DeclinedRecord
from omit_guard.wrap.write import atomic_replace

LOCKED_TEXT = "another omit-guard setup is running"
_LOCK_FILE = "index.lock"


class SetupLocked(RuntimeError):
    pass


def _validated(host: str) -> str:
    if not re.fullmatch(HOST_PATTERN, host):
        raise ConfigError(f"invalid host {host!r}")
    return host


def backup_root(host: str) -> Path:
    return api.data_dir() / "wrap-backups" / _validated(host)


def index_path(host: str) -> Path:
    return backup_root(host) / "index.json"


def _utc_timestamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S.%fZ")


def ensure_backup(host: str, path: Path, original: bytes) -> Path:
    target_dir = backup_root(host) / hashlib.sha256(str(Path(path).resolve()).encode()).hexdigest()
    target_dir.mkdir(parents=True, exist_ok=True)
    target = target_dir / f"{_utc_timestamp()}.orig"
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(original)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    if os.name == "posix":
        os.chmod(target, 0o600)
    return target


def load_index(host: str) -> BackupIndex:
    try:
        data = index_path(host).read_bytes()
    except OSError:
        return BackupIndex()
    return BackupIndex.from_dict(json.loads(data.decode("utf-8")))


def save_index(host: str, index: BackupIndex) -> None:
    path = index_path(host)
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_replace(path, json.dumps(index.to_dict(), sort_keys=True).encode("utf-8"))
    if os.name == "posix":
        os.chmod(path, 0o600)


def put_record(record: BackupRecord) -> None:
    index = load_index(record.host)
    index.records = [
        existing
        for existing in index.records
        if existing.consumed or (existing.host, existing.path, existing.server) != (record.host, record.path, record.server)
    ]
    index.records.append(record)
    index.declined = [item for item in index.declined if (item.path, item.server) != (record.path, record.server)]
    save_index(record.host, index)


def put_declined(host: str, path: Path, server: str) -> None:
    record = DeclinedRecord(host, str(path), server)
    index = load_index(host)
    if record not in index.declined:
        index.declined.append(record)
        save_index(host, index)


def _try_lock(fd: int) -> bool:
    try:
        if os.name == "nt":
            import msvcrt

            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


def _release(fd: int) -> None:
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    os.close(fd)


@contextlib.contextmanager
def run_lock(hosts: Sequence[str]) -> Iterator[None]:
    roots = [backup_root(host) for host in sorted(set(hosts))]
    for root in roots:
        root.mkdir(parents=True, exist_ok=True)
    held: list[int] = []
    try:
        for root in roots:
            # an OS lock dies with its process, so the file is never removed and never goes stale
            fd = os.open(root / _LOCK_FILE, os.O_RDWR | os.O_CREAT, 0o600)
            if not _try_lock(fd):
                os.close(fd)
                raise SetupLocked(LOCKED_TEXT)
            held.append(fd)
        yield
    finally:
        for fd in held:
            _release(fd)
