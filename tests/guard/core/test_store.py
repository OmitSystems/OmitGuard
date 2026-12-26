import sys
from pathlib import Path

import pytest

from omit_guard.api import data_dir
from omit_guard.errors import GuardError
from omit_guard.store import Store

K = "k" * 16


def test_same_value_same_number_and_first_seen_form():
    s = Store.open()
    a = s.get_or_allocate(K, [("PERSON", "john smith", "John Smith"), ("PERSON", "jane roe", "Jane Roe")])
    b = s.get_or_allocate(K, [("PERSON", "john smith", "JOHN SMITH")])
    assert a == [1, 2] and b == [1]
    assert s.reveal(K, "PERSON", 1) == "John Smith"


def test_duplicate_within_one_call_shares_a_number():
    s = Store.open()
    assert s.get_or_allocate(K, [("PERSON", "a", "A"), ("PERSON", "a", "a")]) == [1, 1]


def test_numbering_per_type_per_session():
    s = Store.open()
    assert s.get_or_allocate("a" * 16, [("EMAIL_ADDRESS", "x@y.z", "x@y.z")]) == [1]
    assert s.get_or_allocate("b" * 16, [("EMAIL_ADDRESS", "p@q.r", "p@q.r")]) == [1]
    assert s.get_or_allocate("a" * 16, [("PERSON", "p", "P"), ("EMAIL_ADDRESS", "n@y.z", "n@y.z")]) == [1, 2]


def test_secret_numbered_never_stored():
    s = Store.open()
    n = s.get_or_allocate(K, [("SECRET", "AKIAIOSFODNN7EXAMPLE", "AKIAIOSFODNN7EXAMPLE")])
    s.close()
    assert n == [1]
    raw = (data_dir() / "guard.db").read_bytes()
    assert b"AKIAIOSFODNN7EXAMPLE" not in raw and b"akiaiosfodnn7example" not in raw
    s2 = Store.open()
    assert s2.reveal_all(K) == {}
    assert s2.get_or_allocate(K, [("SECRET", "AKIAIOSFODNN7EXAMPLE", "x")]) == [2]


def test_no_plaintext_or_normalised_value_in_file():
    s = Store.open()
    s.get_or_allocate(K, [("PERSON", "john smith", "John Smith")])
    s.close()
    raw = (data_dir() / "guard.db").read_bytes()
    for wal in data_dir().glob("guard.db-wal"):
        raw += wal.read_bytes()
    assert b"John Smith" not in raw and b"john smith" not in raw


def test_header_frozen():
    Store.open().close()
    assert Store.read_header(data_dir() / "guard.db") == (b"OGST", 1, 0, b"\0" * 16)


def test_busy_timeout_gives_fixed_code():
    s1 = Store.open()
    s2 = Store.open()
    s1._conn.execute("BEGIN IMMEDIATE")
    s2._busy_ms = 100
    with pytest.raises(GuardError) as e:
        s2.get_or_allocate(K, [("PERSON", "a", "A")])
    assert e.value.code == "GUARD_STORE_BUSY"
    assert str(e.value) == "GUARD_STORE_BUSY"


def test_hygiene_purge_is_crypto_erase():
    s = Store.open()
    s.get_or_allocate(K, [("PERSON", "a", "A")])
    assert s.wrapped_key_count(K) == 1
    s.purge_session(K)
    assert s.reveal(K, "PERSON", 1) is None and s.wrapped_key_count(K) == 0
    assert s.last_purge == {"rows": 1, "vacuumed": False, "crypto_erase": True}
    assert s.get_or_allocate(K, [("PERSON", "a", "A")]) == [1]


def test_retention_7_days_on_open():
    s = Store.open()
    s.get_or_allocate(K, [("PERSON", "a", "A")])
    s._age_rows(days=8)
    s.close()
    s2 = Store.open()
    assert s2.reveal(K, "PERSON", 1) is None
    assert s2.allocated_tokens(K) == frozenset()


def test_recent_rows_survive_open():
    s = Store.open()
    s.get_or_allocate(K, [("PERSON", "a", "A")])
    s._age_rows(days=6)
    s.close()
    assert Store.open().reveal(K, "PERSON", 1) == "A"


def test_passphrase_mode_writers_need_no_secret_and_purge_vacuums():
    Store.init_passphrase(path=None, passphrase="pw")
    w = Store.open()
    assert w.mode == 1
    assert w.get_or_allocate(K, [("PERSON", "a", "Ann")]) == [1]
    assert w.get_or_allocate(K, [("PERSON", "a", "Ann")]) == [1]
    assert w.reveal(K, "PERSON", 1) is None
    r = Store.open(passphrase_provider=lambda: "pw")
    assert r.reveal(K, "PERSON", 1) == "Ann"
    assert r.reveal_all(K) == {"PERSON_1": "Ann"}
    r.purge_session(K)
    assert r.last_purge == {"rows": 1, "vacuumed": True, "crypto_erase": False}
    assert r.reveal(K, "PERSON", 1) is None


def test_switch_existing_hygiene_store_keeps_numbers_and_values():
    s = Store.open()
    s.get_or_allocate(K, [("PERSON", "a", "Ann"), ("PERSON", "b", "Bob")])
    s.close()
    Store.init_passphrase(path=None, passphrase="pw")
    r = Store.open(passphrase_provider=lambda: "pw")
    assert r.mode == 1
    assert r.reveal_all(K) == {"PERSON_1": "Ann", "PERSON_2": "Bob"}
    assert r.get_or_allocate(K, [("PERSON", "b", "x"), ("PERSON", "c", "Cy")]) == [2, 3]
    assert Store.read_header(data_dir() / "guard.db")[2] == 1
    with pytest.raises(ValueError):
        Store.init_passphrase(path=None, passphrase="again")


def test_unc_path_uses_rollback_journal_and_warns(tmp_path, recwarn):
    s = Store.open(path=tmp_path / "unc" / "guard.db", _force_unc=True)
    assert s.journal_mode == "delete" and any("rollback" in str(w.message) for w in recwarn)


def test_local_path_uses_wal():
    assert Store.open().journal_mode == "wal"


def test_is_unc_detects_prefixes_without_io():
    from omit_guard.store import is_unc

    assert is_unc(Path("//server/share/guard.db")) and is_unc(r"\\server\share") and not is_unc(Path("C:/x/guard.db"))
    assert not is_unc(r"\\?\C:\x\guard.db") and is_unc(r"\\?\UNC\server\share")


def test_allocated_tokens_lists_numbers_without_values():
    s = Store.open()
    s.get_or_allocate(K, [("PERSON", "a", "A"), ("SECRET", "s", "s")])
    assert s.allocated_tokens(K) == frozenset({"PERSON_1", "SECRET_1"})


def test_policy_roundtrip():
    s = Store.open()
    assert s.policy_get(K) is None
    s.policy_set(K, frozenset({"PERSON"}))
    assert s.policy_get(K) == frozenset({"PERSON"})
    s.policy_set(K, frozenset({"PERSON", "EMAIL_ADDRESS"}))
    assert s.policy_get(K) == frozenset({"PERSON", "EMAIL_ADDRESS"})


def test_bad_magic_fails_closed(tmp_path):
    p = tmp_path / "bad.db"
    Store.open(path=p).close()
    import sqlite3

    c = sqlite3.connect(p)
    c.execute("UPDATE meta SET magic = ?", (b"XXXX",))
    c.commit()
    c.close()
    with pytest.raises(GuardError):
        Store.open(path=p)


def _raw_blobs():
    import sqlite3

    c = sqlite3.connect(data_dir() / "guard.db")
    try:
        sealed = [bytes(r[0]) for r in c.execute("SELECT sealed FROM entries")]
        wrapped = [bytes(r[0]) for r in c.execute("SELECT wrapped_data_key FROM sessions") if r[0]]
    finally:
        c.close()
    return sealed, wrapped


def _disk_bytes():
    out = b""
    for suffix in ("", "-wal", "-shm"):
        p = data_dir() / ("guard.db" + suffix)
        if p.exists():
            out += p.read_bytes()
    return out


@pytest.mark.parametrize("passphrase", [False, True])
def test_purge_leaves_no_old_ciphertext_on_disk(passphrase):
    if passphrase:
        Store.init_passphrase(path=None, passphrase="pw")
    s = Store.open()
    s.get_or_allocate(K, [("PERSON", "a", "Ann")])
    sealed, wrapped = _raw_blobs()
    assert sealed and (passphrase or wrapped)
    s.purge_session(K)
    disk = _disk_bytes()
    for blob in sealed + wrapped:
        assert blob not in disk


def test_purge_checkpoint_busy_fails_closed():
    import sqlite3

    s = Store.open()
    s.get_or_allocate(K, [("PERSON", "a", "Ann")])
    other = sqlite3.connect(data_dir() / "guard.db")
    other.execute("BEGIN")
    other.execute("SELECT * FROM meta").fetchall()
    s._busy_ms = 100
    with pytest.raises(GuardError) as e:
        s.purge_session(K)
    assert e.value.code == "GUARD_STORE_BUSY"
    other.close()


def test_store_opened_before_switch_writes_in_passphrase_mode():
    a = Store.open()
    Store.init_passphrase(path=None, passphrase="pw")
    assert a.get_or_allocate(K, [("PERSON", "a", "Ann")]) == [1]
    assert a.mode == 1
    assert Store.open(passphrase_provider=lambda: "pw").reveal(K, "PERSON", 1) == "Ann"


def test_open_does_not_lock_when_nothing_is_stale():
    import sqlite3

    Store.open().close()
    other = sqlite3.connect(data_dir() / "guard.db", isolation_level=None)
    other.execute("BEGIN IMMEDIATE")
    try:
        Store.open().close()
    finally:
        other.execute("ROLLBACK")
        other.close()


def test_failed_open_closes_connection(monkeypatch):
    closed = []
    real = Store.purge_older_than

    def boom(self, days=7):
        closed.append(self._conn)
        raise GuardError("GUARD_STORE_BUSY")

    s = Store.open()
    s.get_or_allocate(K, [("PERSON", "a", "A")])
    s._age_rows(days=8)
    s.close()
    monkeypatch.setattr(Store, "purge_older_than", boom)
    with pytest.raises(GuardError):
        Store.open()
    with pytest.raises(Exception):
        closed[0].execute("SELECT 1")
    monkeypatch.setattr(Store, "purge_older_than", real)


def test_switch_removes_master_key():
    Store.open().get_or_allocate(K, [("PERSON", "a", "A")])
    assert (data_dir() / "master.key").exists()
    Store.init_passphrase(path=None, passphrase="pw")
    assert not (data_dir() / "master.key").exists()


@pytest.mark.parametrize("passphrase", [False, True])
def test_swapped_sealed_blobs_fail_closed(passphrase):
    import sqlite3

    if passphrase:
        Store.init_passphrase(path=None, passphrase="pw")
    s = Store.open(passphrase_provider=lambda: "pw")
    s.get_or_allocate(K, [("PERSON", "a", "Ann"), ("PERSON", "b", "Bob")])
    c = sqlite3.connect(data_dir() / "guard.db", isolation_level=None)
    (s1,), (s2,) = c.execute("SELECT sealed FROM entries ORDER BY n").fetchall()
    c.execute("UPDATE entries SET sealed = ? WHERE n = 1", (s2,))
    c.execute("UPDATE entries SET sealed = ? WHERE n = 2", (s1,))
    c.close()
    with pytest.raises(GuardError) as e:
        s.reveal(K, "PERSON", 1)
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"
    with pytest.raises(GuardError):
        s.reveal_all(K)


def test_wrong_passphrase_is_guard_error_at_store():
    Store.init_passphrase(path=None, passphrase="pw")
    Store.open().get_or_allocate(K, [("PERSON", "a", "Ann")])
    with pytest.raises(GuardError) as e:
        Store.open(passphrase_provider=lambda: "bad").reveal(K, "PERSON", 1)
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"


def test_non_database_file_is_guard_error(tmp_path):
    p = tmp_path / "junk.db"
    p.write_bytes(b"this is not a sqlite database at all" * 100)
    with pytest.raises(GuardError) as e:
        Store.open(path=p)
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"


def test_hygiene_nonces_and_blobs_differ_across_sessions():
    s = Store.open()
    s.get_or_allocate("a" * 16, [("PERSON", "x", "Same")])
    s.get_or_allocate("b" * 16, [("PERSON", "x", "Same")])
    sealed, wrapped = _raw_blobs()
    assert len(set(sealed)) == 2 and len({b[:12] for b in sealed}) == 2
    assert len(set(wrapped)) == 2 and len({b[:12] for b in wrapped}) == 2


def test_secret_not_in_wal_either():
    s = Store.open()
    s.get_or_allocate(K, [("SECRET", "AKIAIOSFODNN7EXAMPLE", "AKIAIOSFODNN7EXAMPLE")])
    disk = _disk_bytes()
    assert b"AKIAIOSFODNN7EXAMPLE" not in disk and b"akiaiosfodnn7example" not in disk


def test_tampered_wrapped_key_fails_switch_and_leaves_mode_0():
    import sqlite3

    s = Store.open()
    s.get_or_allocate("a" * 16, [("PERSON", "a", "Ann")])
    s.get_or_allocate("b" * 16, [("PERSON", "b", "Bob")])
    s.close()
    c = sqlite3.connect(data_dir() / "guard.db", isolation_level=None)
    c.execute("UPDATE sessions SET wrapped_data_key = zeroblob(60) WHERE session_key = ?", ("b" * 16,))
    c.close()
    with pytest.raises(GuardError) as e:
        Store.init_passphrase(path=None, passphrase="pw")
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"
    assert Store.read_header(data_dir() / "guard.db")[2] == 0
    assert (data_dir() / "master.key").exists()
    assert Store.open().reveal("a" * 16, "PERSON", 1) == "Ann"


def test_secret_only_session_purge_leaves_no_wrapped_key_on_disk():
    s = Store.open()
    s.get_or_allocate(K, [("SECRET", "s", "s")])
    _, wrapped = _raw_blobs()
    assert wrapped
    s.purge_session(K)
    disk = _disk_bytes()
    assert all(w not in disk for w in wrapped)


def test_first_open_race_absorbs_wal_switch_contention(tmp_path):
    import threading
    from omit_guard.store import Store
    errors = []
    for i in range(40):
        path = tmp_path / f"r{i}" / "guard.db"
        barrier = threading.Barrier(4)

        def run():
            barrier.wait()
            try:
                Store.open(path=path).close()
            except BaseException as e:
                errors.append(e)

        threads = [threading.Thread(target=run) for _ in range(4)]
        [t.start() for t in threads]
        [t.join() for t in threads]
    assert errors == []
