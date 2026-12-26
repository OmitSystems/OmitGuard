import hashlib
import hmac
import os
import sqlite3
import time
import warnings
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from . import keys
from .errors import GuardError
from .types import NEVER_STORED

MAGIC = b"OGST"
FORMAT_VERSION = 1
RETENTION_DAYS = 7
_ZERO_SALT = b"\0" * 16
_DAY = 86400

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(
  id INTEGER PRIMARY KEY CHECK (id = 1), magic BLOB NOT NULL, version INTEGER NOT NULL,
  mode INTEGER NOT NULL, salt BLOB NOT NULL, pub BLOB, wrapped_priv BLOB);
CREATE TABLE IF NOT EXISTS sessions(
  session_key TEXT PRIMARY KEY, wrapped_data_key BLOB, lookup_salt BLOB NOT NULL, last_used INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS entries(
  session_key TEXT NOT NULL, entity_type TEXT NOT NULL, n INTEGER NOT NULL, tag BLOB NOT NULL,
  sealed BLOB NOT NULL, created_at INTEGER NOT NULL,
  PRIMARY KEY (session_key, entity_type, n), UNIQUE (session_key, entity_type, tag));
CREATE TABLE IF NOT EXISTS counters(
  session_key TEXT NOT NULL, entity_type TEXT NOT NULL, next_n INTEGER NOT NULL,
  PRIMARY KEY (session_key, entity_type));
CREATE TABLE IF NOT EXISTS policy(
  session_key TEXT PRIMARY KEY, types TEXT NOT NULL, updated_at INTEGER NOT NULL);
"""


def is_unc(path) -> bool:
    s = str(path).replace("/", "\\")
    if s.startswith("\\\\?\\"):
        return s.upper().startswith("\\\\?\\UNC\\")
    return s.startswith("\\\\")


@contextmanager
def _mapped():
    try:
        yield
    except sqlite3.DatabaseError as e:
        msg = str(e).lower()
        if isinstance(e, sqlite3.OperationalError) and ("locked" in msg or "busy" in msg):
            raise GuardError("GUARD_STORE_BUSY") from None
        raise GuardError("GUARD_SOURCE_UNREADABLE") from None


@contextmanager
def _crypto():
    try:
        yield
    except (ValueError, InvalidTag):
        raise GuardError("GUARD_SOURCE_UNREADABLE") from None


def _aad(session_key: str, entity_type: str, n: int) -> bytes:
    return f"{session_key}|{entity_type}|{n}".encode()


class Store:
    def __init__(self, conn: sqlite3.Connection, path: Path, mode: int, journal_mode: str,
                 passphrase_provider: Callable[[], str] | None):
        self._conn = conn
        self._path = path
        self.mode = mode
        self.journal_mode = journal_mode
        self._provider = passphrase_provider
        self._busy_ms = 5000
        self._master: bytes | None = None
        self._priv: bytes | None = None
        self._pub: bytes | None = None
        self.last_purge: dict | None = None

    @staticmethod
    def _connect(path: Path, force_unc: bool) -> tuple[sqlite3.Connection, str]:
        path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=5, isolation_level=None)
        try:
            with _mapped():
                conn.execute("PRAGMA busy_timeout=5000")
                conn.execute("PRAGMA secure_delete=ON")
                if force_unc or is_unc(path):
                    warnings.warn("rollback journal: network path", stacklevel=3)
                    journal = Store._set_journal(conn, "DELETE")
                else:
                    journal = Store._set_journal(conn, "WAL")
        except BaseException:
            conn.close()
            raise
        return conn, journal.lower()

    @staticmethod
    def _set_journal(conn: sqlite3.Connection, mode: str, wait_s: float = 5.0) -> str:
        # SQLite returns BUSY at once, skipping busy_timeout, when two connections race the journal switch
        deadline = time.monotonic() + wait_s
        while True:
            try:
                return conn.execute(f"PRAGMA journal_mode={mode}").fetchone()[0]
            except sqlite3.OperationalError as e:
                if "locked" not in str(e).lower() or time.monotonic() >= deadline:
                    raise
                time.sleep(0.01)

    @staticmethod
    def _default_path() -> Path:
        from .api import data_dir

        return data_dir() / "guard.db"

    @classmethod
    def open(cls, *, path: Path | None = None, passphrase_provider: Callable[[], str] | None = None,
             _force_unc: bool = False) -> "Store":
        path = Path(path) if path is not None else cls._default_path()
        conn, journal = cls._connect(path, _force_unc)
        try:
            with _mapped():
                row = cls._header_row(conn)
                if row is None:
                    conn.execute("BEGIN IMMEDIATE")
                    try:
                        for stmt in _SCHEMA.split(";"):
                            if stmt.strip():
                                conn.execute(stmt)
                        conn.execute(
                            "INSERT OR IGNORE INTO meta(id, magic, version, mode, salt) VALUES (1, ?, ?, 0, ?)",
                            (MAGIC, FORMAT_VERSION, _ZERO_SALT),
                        )
                        conn.execute("COMMIT")
                    except BaseException:
                        conn.execute("ROLLBACK")
                        raise
                    row = cls._header_row(conn)
            if row[0] != MAGIC or row[1] != FORMAT_VERSION or row[2] not in (0, 1):
                raise GuardError("GUARD_SOURCE_UNREADABLE")
            with _mapped():
                conn.execute("CREATE TABLE IF NOT EXISTS notes(session_key TEXT PRIMARY KEY, shown_at INTEGER NOT NULL)")
            store = cls(conn, path, row[2], journal, passphrase_provider)
            store._pub = row[3]
            if store._has_stale(RETENTION_DAYS):
                store.purge_older_than(RETENTION_DAYS)
        except BaseException:
            conn.close()
            raise
        return store

    @staticmethod
    def _header_row(conn: sqlite3.Connection):
        try:
            return conn.execute("SELECT magic, version, mode, pub FROM meta WHERE id = 1").fetchone()
        except sqlite3.OperationalError as e:
            if "no such table" in str(e):
                return None
            raise

    def _has_stale(self, days: int) -> bool:
        cutoff = int(time.time()) - days * _DAY
        with _mapped():
            return bool(self._conn.execute(
                "SELECT EXISTS(SELECT 1 FROM entries WHERE created_at < ?) OR EXISTS(SELECT 1 FROM sessions WHERE last_used < ?)"
                " OR EXISTS(SELECT 1 FROM policy WHERE updated_at < ?)", (cutoff, cutoff, cutoff)).fetchone()[0])

    @staticmethod
    def read_header(path: Path) -> tuple[bytes, int, int, bytes]:
        conn = sqlite3.connect(f"file:{Path(path).as_posix()}?mode=ro", uri=True, timeout=5)
        try:
            with _mapped():
                magic, version, mode, salt = conn.execute("SELECT magic, version, mode, salt FROM meta WHERE id = 1").fetchone()
        finally:
            conn.close()
        return bytes(magic), version, mode, bytes(salt)

    @classmethod
    def init_passphrase(cls, *, path: Path | None, passphrase: str) -> None:
        store = cls.open(path=path)
        try:
            if store.mode == 1:
                raise ValueError("already in passphrase mode")
            store._switch_to_passphrase(passphrase)
        finally:
            store.close()

    def _switch_to_passphrase(self, passphrase: str) -> None:
        salt = os.urandom(16)
        priv, pub = keys.gen_x25519()
        wrapped = keys.wrap_private(priv, passphrase, salt)
        with self._tx():
            if self._conn.execute("SELECT mode FROM meta WHERE id = 1").fetchone()[0] == 1:
                raise ValueError("already in passphrase mode")
            sessions = self._conn.execute("SELECT session_key, wrapped_data_key, lookup_salt FROM sessions").fetchall()
            with _crypto():
                for session_key, wrapped_dk, lookup_salt in sessions:
                    data_key, lookup_key = self._session_keys(session_key, bytes(wrapped_dk), bytes(lookup_salt))
                    for entity_type, n, sealed in self._conn.execute(
                        "SELECT entity_type, n, sealed FROM entries WHERE session_key = ?", (session_key,)
                    ).fetchall():
                        aad = _aad(session_key, entity_type, n)
                        value = self._open_value(data_key, bytes(sealed), aad)
                        self._conn.execute(
                            "UPDATE entries SET sealed = ? WHERE session_key = ? AND entity_type = ? AND n = ?",
                            (keys.seal_to_public(pub, value.encode("utf-8"), aad), session_key, entity_type, n),
                        )
                    self._conn.execute(
                        "UPDATE sessions SET wrapped_data_key = NULL, lookup_salt = ? WHERE session_key = ?",
                        (lookup_key, session_key),
                    )
            self._conn.execute(
                "UPDATE meta SET mode = 1, salt = ?, pub = ?, wrapped_priv = ? WHERE id = 1", (salt, pub, wrapped)
            )
        self.mode, self._pub, self._master = 1, pub, None
        self._scrub()
        master = self._path.parent / "master.key"
        try:
            master.write_bytes(os.urandom(master.stat().st_size))
            master.unlink()
        except OSError:
            pass

    @contextmanager
    def _tx(self):
        with _mapped():
            self._conn.execute(f"PRAGMA busy_timeout={int(self._busy_ms)}")
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._refresh()
                yield
                self._conn.execute("COMMIT")
            except BaseException:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise

    def _refresh(self) -> None:
        mode, pub = self._conn.execute("SELECT mode, pub FROM meta WHERE id = 1").fetchone()
        if mode != self.mode:
            self.mode, self._master, self._priv = mode, None, None
        self._pub = pub

    def _scrub(self, vacuum: bool = True) -> None:
        with _mapped():
            self._conn.execute(f"PRAGMA busy_timeout={int(self._busy_ms)}")
            if vacuum:
                self._conn.execute("VACUUM")
            if self.journal_mode == "wal" and self._conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()[0]:
                raise GuardError("GUARD_STORE_BUSY")

    def _master_key(self) -> bytes:
        if self._master is None:
            self._master = keys.load_or_create_master(self._path.parent)
        return self._master

    def _session_keys(self, session_key: str, wrapped_dk: bytes, lookup_salt: bytes) -> tuple[bytes, bytes]:
        kek, lookup_key = keys.derive_session_keys(self._master_key(), session_key + ":" + lookup_salt.hex())
        try:
            return AESGCM(kek).decrypt(wrapped_dk[:12], wrapped_dk[12:], None), lookup_key
        except InvalidTag:
            raise ValueError("session key unavailable") from None

    @staticmethod
    def _open_value(data_key: bytes, sealed: bytes, aad: bytes) -> str:
        return AESGCM(data_key).decrypt(sealed[:12], sealed[12:], aad).decode("utf-8")

    def _new_session(self, session_key: str) -> None:
        now = int(time.time())
        if self.mode == 1:
            self._conn.execute(
                "INSERT INTO sessions(session_key, wrapped_data_key, lookup_salt, last_used) VALUES (?, NULL, ?, ?)",
                (session_key, os.urandom(32), now),
            )
            return
        salt = os.urandom(16)
        kek, _ = keys.derive_session_keys(self._master_key(), session_key + ":" + salt.hex())
        nonce = os.urandom(12)
        wrapped = nonce + AESGCM(kek).encrypt(nonce, os.urandom(32), None)
        self._conn.execute(
            "INSERT INTO sessions(session_key, wrapped_data_key, lookup_salt, last_used) VALUES (?, ?, ?, ?)",
            (session_key, wrapped, salt, now),
        )

    def _seal(self, data_key: bytes | None, value: str, aad: bytes) -> bytes:
        if self.mode == 1:
            return keys.seal_to_public(self._pub, value.encode("utf-8"), aad)
        nonce = os.urandom(12)
        return nonce + AESGCM(data_key).encrypt(nonce, value.encode("utf-8"), aad)

    def get_or_allocate(self, session_key: str, items: list[tuple[str, str, str]]) -> list[int]:
        out: list[int] = []
        now = int(time.time())
        with _crypto(), self._tx():
            row = self._conn.execute(
                "SELECT wrapped_data_key, lookup_salt FROM sessions WHERE session_key = ?", (session_key,)
            ).fetchone()
            if row is None:
                self._new_session(session_key)
                row = self._conn.execute(
                    "SELECT wrapped_data_key, lookup_salt FROM sessions WHERE session_key = ?", (session_key,)
                ).fetchone()
            if self.mode == 1:
                data_key, lookup_key = None, bytes(row[1])
            else:
                data_key, lookup_key = self._session_keys(session_key, bytes(row[0]), bytes(row[1]))
            for entity_type, normalised, surface in items:
                tag = None
                if entity_type not in NEVER_STORED:
                    tag = hmac.new(lookup_key, entity_type.encode() + b"\0" + normalised.encode("utf-8"),
                                   hashlib.sha256).digest()
                    hit = self._conn.execute(
                        "SELECT n FROM entries WHERE session_key = ? AND entity_type = ? AND tag = ?",
                        (session_key, entity_type, tag),
                    ).fetchone()
                    if hit:
                        out.append(hit[0])
                        continue
                c = self._conn.execute(
                    "SELECT next_n FROM counters WHERE session_key = ? AND entity_type = ?", (session_key, entity_type)
                ).fetchone()
                n = c[0] if c else 1
                self._conn.execute(
                    "INSERT OR REPLACE INTO counters(session_key, entity_type, next_n) VALUES (?, ?, ?)",
                    (session_key, entity_type, n + 1),
                )
                if tag is not None:
                    self._conn.execute(
                        "INSERT INTO entries(session_key, entity_type, n, tag, sealed, created_at) VALUES (?, ?, ?, ?, ?, ?)",
                        (session_key, entity_type, n, tag, self._seal(data_key, surface, _aad(session_key, entity_type, n)), now),
                    )
                out.append(n)
            self._conn.execute("UPDATE sessions SET last_used = ? WHERE session_key = ?", (now, session_key))
        return out

    def _private(self) -> bytes | None:
        if self._priv is None:
            if self._provider is None:
                return None
            with _mapped():
                salt, wrapped = self._conn.execute("SELECT salt, wrapped_priv FROM meta WHERE id = 1").fetchone()
            self._priv = keys.unwrap_private(bytes(wrapped), self._provider(), bytes(salt))
        return self._priv

    def _decrypt_rows(self, session_key: str, rows: list[tuple]) -> list[str | None]:
        if not rows:
            return []
        if self.mode == 1:
            priv = self._private()
            if priv is None:
                return [None] * len(rows)
            return [keys.open_sealed(priv, bytes(r[2]), _aad(session_key, r[0], r[1])).decode("utf-8") for r in rows]
        with _mapped():
            sess = self._conn.execute(
                "SELECT wrapped_data_key, lookup_salt FROM sessions WHERE session_key = ?", (session_key,)
            ).fetchone()
        if sess is None:
            return [None] * len(rows)
        data_key, _ = self._session_keys(session_key, bytes(sess[0]), bytes(sess[1]))
        return [self._open_value(data_key, bytes(r[2]), _aad(session_key, r[0], r[1])) for r in rows]

    def reveal(self, session_key: str, entity_type: str, n: int) -> str | None:
        if entity_type in NEVER_STORED:
            return None
        with _mapped():
            self._refresh()
            row = self._conn.execute(
                "SELECT entity_type, n, sealed FROM entries WHERE session_key = ? AND entity_type = ? AND n = ?",
                (session_key, entity_type, n),
            ).fetchone()
        with _crypto():
            return self._decrypt_rows(session_key, [row])[0] if row else None

    def reveal_all(self, session_key: str) -> dict[str, str]:
        with _mapped():
            self._refresh()
            rows = self._conn.execute(
                "SELECT entity_type, n, sealed FROM entries WHERE session_key = ? ORDER BY entity_type, n", (session_key,)
            ).fetchall()
        with _crypto():
            values = self._decrypt_rows(session_key, rows)
        return {f"{r[0]}_{r[1]}": v for r, v in zip(rows, values) if v is not None}

    def allocated_tokens(self, session_key: str) -> frozenset[str]:
        with _mapped():
            rows = self._conn.execute(
                "SELECT entity_type, next_n FROM counters WHERE session_key = ?", (session_key,)
            ).fetchall()
        return frozenset(f"{t}_{n}" for t, nxt in rows for n in range(1, nxt))

    def policy_get(self, session_key: str) -> frozenset[str] | None:
        with _mapped():
            row = self._conn.execute("SELECT types FROM policy WHERE session_key = ?", (session_key,)).fetchone()
        if row is None:
            return None
        return frozenset(t for t in row[0].split(",") if t)

    def policy_update(self, session_key: str, fn: Callable[[frozenset[str] | None], frozenset[str]]) -> frozenset[str]:
        with self._tx():
            row = self._conn.execute("SELECT types FROM policy WHERE session_key = ?", (session_key,)).fetchone()
            new = fn(None if row is None else frozenset(t for t in row[0].split(",") if t))
            self._conn.execute(
                "INSERT OR REPLACE INTO policy(session_key, types, updated_at) VALUES (?, ?, ?)",
                (session_key, ",".join(sorted(new)), int(time.time())),
            )
        return new

    def policy_touch(self, session_key: str) -> None:
        with self._tx():
            self._conn.execute("UPDATE policy SET updated_at = ? WHERE session_key = ?", (int(time.time()), session_key))

    def policy_set(self, session_key: str, types: frozenset[str]) -> None:
        with self._tx():
            self._conn.execute(
                "INSERT OR REPLACE INTO policy(session_key, types, updated_at) VALUES (?, ?, ?)",
                (session_key, ",".join(sorted(types)), int(time.time())),
            )

    def note_claim(self, session_key: str) -> bool:
        with self._tx():
            return self._conn.execute(
                "INSERT OR IGNORE INTO notes(session_key, shown_at) VALUES (?, ?)", (session_key, int(time.time()))
            ).rowcount == 1

    def _finish_purge(self, rows: int, sessions: int) -> int:
        vacuumed = self.mode == 1 and rows + sessions > 0
        if rows + sessions > 0:
            self._scrub(vacuum=vacuumed)
        self.last_purge = {"rows": rows, "vacuumed": vacuumed, "crypto_erase": self.mode == 0}
        return rows

    def purge_session(self, session_key: str) -> int:
        with self._tx():
            rows = self._conn.execute("DELETE FROM entries WHERE session_key = ?", (session_key,)).rowcount
            self._conn.execute("DELETE FROM counters WHERE session_key = ?", (session_key,))
            self._conn.execute("DELETE FROM notes WHERE session_key = ?", (session_key,))
            sessions = self._conn.execute("DELETE FROM sessions WHERE session_key = ?", (session_key,)).rowcount
        return self._finish_purge(rows, sessions)

    def purge_older_than(self, days: int = RETENTION_DAYS) -> int:
        cutoff = int(time.time()) - days * _DAY
        with self._tx():
            stale = "SELECT session_key FROM sessions WHERE last_used < ?"
            rows = self._conn.execute(
                f"DELETE FROM entries WHERE created_at < ? OR session_key IN ({stale})", (cutoff, cutoff)
            ).rowcount
            self._conn.execute(f"DELETE FROM counters WHERE session_key IN ({stale})", (cutoff,))
            sessions = self._conn.execute("DELETE FROM sessions WHERE last_used < ?", (cutoff,)).rowcount
            self._conn.execute("DELETE FROM policy WHERE updated_at < ?", (cutoff,))
            self._conn.execute("DELETE FROM notes WHERE shown_at < ?", (cutoff,))
        return self._finish_purge(rows, sessions)

    def wrapped_key_count(self, session_key: str) -> int:
        return self._conn.execute(
            "SELECT COUNT(*) FROM sessions WHERE session_key = ? AND wrapped_data_key IS NOT NULL", (session_key,)
        ).fetchone()[0]

    def _age_rows(self, days: int) -> None:
        delta = days * _DAY
        with self._tx():
            self._conn.execute("UPDATE entries SET created_at = created_at - ?", (delta,))
            self._conn.execute("UPDATE sessions SET last_used = last_used - ?", (delta,))
            self._conn.execute("UPDATE policy SET updated_at = updated_at - ?", (delta,))

    def close(self) -> None:
        self._conn.close()
