import sys
import types as t

import pytest

from omit_guard import keys
from omit_guard.keys import (
    derive_session_keys, gen_x25519, open_sealed, seal_master, seal_to_public,
    unseal_master, unwrap_private, wrap_private,
)


def test_master_roundtrip():
    assert unseal_master(seal_master(b"k" * 32)) == b"k" * 32


def test_scrypt_params_do_not_raise_valueerror():
    blob = wrap_private(b"p" * 32, "pw", b"s" * 16)
    assert unwrap_private(blob, "pw", b"s" * 16) == b"p" * 32


def test_wrong_passphrase():
    with pytest.raises(ValueError):
        unwrap_private(wrap_private(b"p" * 32, "pw", b"s" * 16), "no", b"s" * 16)


def test_seal_open_needs_private_only():
    priv, pub = gen_x25519()
    assert open_sealed(priv, seal_to_public(pub, b"John")) == b"John"


def test_sealed_is_randomised_and_wrong_key_fails():
    priv, pub = gen_x25519()
    assert seal_to_public(pub, b"John") != seal_to_public(pub, b"John")
    other, _ = gen_x25519()
    with pytest.raises(ValueError):
        open_sealed(other, seal_to_public(pub, b"John"))


def test_session_keys_differ():
    assert derive_session_keys(b"m" * 32, "a" * 16) != derive_session_keys(b"m" * 32, "b" * 16)
    data, lookup = derive_session_keys(b"m" * 32, "a" * 16)
    assert data != lookup and len(data) == len(lookup) == 32


def test_no_keyring_backend_falls_back_to_owner_only_file(monkeypatch):
    def no_backend(*a, **k):
        raise RuntimeError("no backend")

    monkeypatch.setitem(sys.modules, "keyring", t.SimpleNamespace(get_password=no_backend, set_password=no_backend))
    monkeypatch.setattr(keys.os, "name", "posix", raising=False)
    assert keys.unseal_master(keys.seal_master(b"k" * 32)) == b"k" * 32


def test_load_or_create_master_is_stable(tmp_path):
    a = keys.load_or_create_master(tmp_path)
    assert len(a) == 32 and keys.load_or_create_master(tmp_path) == a


def test_seal_aad_binds_context():
    priv, pub = gen_x25519()
    sealed = seal_to_public(pub, b"John", b"a")
    assert open_sealed(priv, sealed, b"a") == b"John"
    with pytest.raises(ValueError):
        open_sealed(priv, sealed, b"b")


def test_concurrent_master_creation_agrees_with_racy_keyring(monkeypatch, tmp_path):
    import threading
    import time

    store = {}

    def get_password(service, user):
        return store.get(user)

    def set_password(service, user, value):
        time.sleep(0.05)
        store[user] = value

    monkeypatch.setitem(sys.modules, "keyring", t.SimpleNamespace(get_password=get_password, set_password=set_password))
    monkeypatch.setattr(keys, "_use_dpapi", lambda: False)
    results, errors = [], []

    def run():
        try:
            results.append(keys.load_or_create_master(tmp_path))
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=run) for _ in range(6)]
    [x.start() for x in threads]
    [x.join() for x in threads]
    assert not errors and len(set(results)) == 1


def test_steal_does_not_remove_a_fresh_lock(tmp_path):
    lock = tmp_path / "master.lock"
    keys._create_lock(lock)
    seen = keys._lock_id(lock)
    lock.unlink()
    keys._create_lock(lock)
    keys._steal(lock, seen)
    assert lock.exists()


def test_steal_removes_the_stale_lock_it_saw(tmp_path):
    lock = tmp_path / "master.lock"
    lock.write_bytes(b"")
    keys._steal(lock, keys._lock_id(lock))
    assert not lock.exists()


def test_publish_never_overwrites_an_existing_master(monkeypatch, tmp_path):
    real = keys.seal_master

    def racing_seal(raw):
        (tmp_path / "master.key").write_bytes(real(b"X" * 32))
        return real(raw)

    monkeypatch.setattr(keys, "seal_master", racing_seal)
    assert keys.load_or_create_master(tmp_path) == b"X" * 32


def test_processes_agree_on_one_master(tmp_path):
    import os
    import pathlib
    import subprocess

    src = str(pathlib.Path(keys.__file__).resolve().parent.parent)
    code = "import sys, pathlib; from omit_guard import keys; print(keys.load_or_create_master(pathlib.Path(sys.argv[1])).hex())"
    env = {**os.environ, "PYTHONPATH": src}
    procs = [subprocess.Popen([sys.executable, "-c", code, str(tmp_path)], env=env, stdout=subprocess.PIPE) for _ in range(4)]
    outs = {p.communicate()[0].strip() for p in procs}
    assert len(outs) == 1 and all(p.returncode == 0 for p in procs)


def test_lock_open_denied_while_delete_pending_is_contention_not_failure(monkeypatch, tmp_path):
    real = keys.os.open
    calls = []

    def flaky(path, *a, **k):
        if str(path).endswith("master.lock") and not calls:
            calls.append(path)
            raise PermissionError(13, "Permission denied")
        return real(path, *a, **k)

    monkeypatch.setattr(keys.os, "open", flaky)
    assert len(keys.load_or_create_master(tmp_path)) == 32 and calls


def test_fresh_lock_is_told_apart_when_inode_and_mtime_repeat(tmp_path):
    import os

    lock = tmp_path / "master.lock"
    keys._create_lock(lock)
    seen = keys._lock_id(lock)
    with open(lock, "r+b") as same_inode:
        same_inode.write(b"x" * 16)
    os.utime(lock, ns=(seen[0], seen[0]))
    keys._steal(lock, seen)
    assert lock.exists()
