import hashlib
import os
import stat

import pytest

from omit_guard.wrap import backup
from omit_guard.wrap.backup import (
    LOCKED_TEXT,
    SetupLocked,
    backup_root,
    ensure_backup,
    index_path,
    load_index,
    put_declined,
    put_record,
    run_lock,
    save_index,
)
from omit_guard.wrap.errors import ConfigError
from omit_guard.wrap.types import BackupIndex, BackupRecord, DeclinedRecord


def test_backups_are_byte_exact_unique_and_private(tmp_path, monkeypatch):
    source = tmp_path / "config.json"
    original = b'{"env":{"TOKEN":"not-a-real-secret"}}\r\n'
    monkeypatch.setattr(backup, "_utc_timestamp", iter(["20261219T010203.000001Z", "20261219T010203.000002Z"]).__next__)
    first = ensure_backup("codex", source, original)
    second = ensure_backup("codex", source, original)
    assert first != second and first.read_bytes() == original and second.read_bytes() == original
    assert first.parent.name == hashlib.sha256(str(source.resolve()).encode()).hexdigest()
    if os.name != "nt":
        assert stat.S_IMODE(first.stat().st_mode) == 0o600


def test_index_round_trip_has_records_and_declined(tmp_path):
    index = BackupIndex(records=[BackupRecord("codex", "/x", "data", "entry", "a" * 64, "b" * 64, "/backup")], declined=[DeclinedRecord("codex", "/x", "other")])
    with run_lock(["codex"]):
        save_index("codex", index)
        assert load_index("codex").to_dict() == index.to_dict()


def test_second_run_fails_fast_and_writes_nothing(tmp_path):
    before = set(tmp_path.rglob("*"))
    with run_lock(["codex"]):
        with pytest.raises(SetupLocked) as caught:
            with run_lock(["codex"]):
                pass
    assert str(caught.value) == LOCKED_TEXT
    assert not list(backup_root("codex").glob(".omit-guard-*.tmp"))
    assert not index_path("codex").exists()


def test_host_path_traversal_is_refused():
    with pytest.raises(ConfigError):
        backup_root("../codex")


def test_posix_permission_copy_tolerates_a_missing_source(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from omit_guard.wrap import write

    modes = []
    monkeypatch.setattr(write, "os", SimpleNamespace(name="posix", path=os.path, stat=os.stat,
                                                     chmod=lambda path, mode: modes.append(mode)))
    write._copy_permissions(tmp_path / "missing.json", tmp_path / "new.tmp")
    assert modes == []


def test_first_save_creates_a_private_index(tmp_path):
    save_index("codex", BackupIndex())
    assert index_path("codex").exists()
    if os.name != "nt":
        assert stat.S_IMODE(index_path("codex").stat().st_mode) == 0o600


def test_wrapping_clears_the_declined_entry(tmp_path):
    put_declined("codex", "/x", "data")
    put_declined("codex", "/x", "other")
    put_record(BackupRecord("codex", "/x", "data", "entry", "a" * 64, "b" * 64, "/backup"))
    assert [item.server for item in load_index("codex").declined] == ["other"]


def test_leftover_lock_file_does_not_block_setup(tmp_path):
    backup_root("codex").mkdir(parents=True)
    (backup_root("codex") / "index.lock").write_bytes(b"")
    with run_lock(["codex"]):
        pass


def test_lock_held_by_another_process_is_freed_when_it_dies(tmp_path):
    import signal
    import subprocess
    import sys
    from pathlib import Path

    holder = subprocess.Popen(
        [sys.executable, "-c",
         "import os, sys\nfrom omit_guard.wrap.backup import run_lock\n"
         "with run_lock(['codex']):\n    print(os.getpid(), flush=True)\n    sys.stdin.read()"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        env={**os.environ, "PYTHONPATH": str(Path(backup.__file__).parents[2])})
    # a Windows venv python.exe is a launcher, so kill the pid that really holds the lock
    pid = int(holder.stdout.readline())
    try:
        with pytest.raises(SetupLocked):
            with run_lock(["codex"]):
                pass
    finally:
        os.kill(pid, signal.SIGTERM)
        holder.wait(timeout=30)
        holder.communicate(timeout=30)
    with run_lock(["codex"]):
        pass
