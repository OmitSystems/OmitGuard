from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, MutableMapping, Protocol

PROXY_MODULE = "omit_guard.proxy"

URL_WRITE_HOSTS = frozenset({"antigravity"})
STDIO_WRITE_HOSTS = frozenset({"claude-code", "copilot-cli", "antigravity", "codex"})

DENIED_HEADERS = frozenset({"host", "content-length", "transfer-encoding", "mcp-session-id", "cookie", "connection"})

ENV_VAR_PATTERN = "[A-Za-z_][A-Za-z0-9_]*"
HEADER_NAME_PATTERN = "[A-Za-z0-9_-]{1,64}"
HOST_PATTERN = "[A-Za-z0-9][A-Za-z0-9_-]{0,63}"

SETUP_STATE_FILE = "setup-state.json"

Entry = dict[str, Any]
Kind = Literal["stdio", "url", "unknown"]
State = Literal["wrapped", "unwrapped", "own", "declined", "unreadable"]


@dataclass(frozen=True)
class Server:
    host: str
    path: Path
    name: str
    kind: Literal["stdio", "url"]
    scope: str
    entry: Entry
    writable: bool
    original_entry_bytes: str
    header_env_documented: bool = False


@dataclass(frozen=True)
class WrapPlan:
    server: Server
    entry: Entry
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class Found:
    server: Server | None
    host: str
    path: Path
    scope: str
    name: str
    kind: Kind
    state: State
    reason: str | None = None
    config: HostConfig | None = field(default=None, compare=False, repr=False)


@dataclass(frozen=True)
class BackupRecord:
    host: str
    path: str
    server: str
    original_entry_bytes: str
    wrapped_entry_sha256: str
    file_sha256_before: str
    backup_file: str
    consumed: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "path": self.path,
            "server": self.server,
            "original_entry_bytes": self.original_entry_bytes,
            "wrapped_entry_sha256": self.wrapped_entry_sha256,
            "file_sha256_before": self.file_sha256_before,
            "backup_file": self.backup_file,
            "consumed": self.consumed,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> BackupRecord:
        return cls(
            host=value["host"],
            path=value["path"],
            server=value["server"],
            original_entry_bytes=value["original_entry_bytes"],
            wrapped_entry_sha256=value["wrapped_entry_sha256"],
            file_sha256_before=value["file_sha256_before"],
            backup_file=value["backup_file"],
            consumed=value["consumed"],
        )


@dataclass(frozen=True)
class DeclinedRecord:
    host: str
    path: str
    server: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "host": self.host,
            "path": self.path,
            "server": self.server,
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> DeclinedRecord:
        return cls(
            host=value["host"],
            path=value["path"],
            server=value["server"],
        )


@dataclass
class BackupIndex:
    records: list[BackupRecord] = field(default_factory=list)
    declined: list[DeclinedRecord] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "records": [record.to_dict() for record in self.records],
            "declined": [record.to_dict() for record in self.declined],
        }

    @classmethod
    def from_dict(cls, value: dict[str, Any]) -> BackupIndex:
        return cls(
            records=[BackupRecord.from_dict(record) for record in value.get("records", [])],
            declined=[DeclinedRecord.from_dict(record) for record in value.get("declined", [])],
        )


@dataclass(frozen=True)
class SetupState:
    unwrapped: int
    declined: int
    timestamp: str


class HostConfig(Protocol):
    host: str
    path: Path
    expected_root: Path
    originals: MutableMapping[str, str]
    file_sha256_before: str
    mtime_ns: int

    def load(self) -> bytes: ...

    def servers(self) -> list[Server]: ...

    def wrap(self, name: str, plan: WrapPlan) -> None: ...

    def unwrap(self, name: str) -> None: ...

    def dump(self) -> bytes: ...

    def entry_sha256(self, name: str) -> str: ...


URL_ENTRY_RULES = {
    "antigravity": {"writable": True, "type": "remove", "url_keys": ("url", "serverUrl"), "headers": "header-env", "variables": "refuse", "oauth": "refuse", "env": "keep", "cwd": "keep-no-add"},
    "claude-code": {"writable": False, "type": "stdio-or-remove", "url_keys": ("url",), "headers": "remove", "env": "keep"},
    "copilot-cli": {"writable": False, "type": "local", "url_keys": ("url",), "headers": "remove", "tools": "keep", "env": "keep"},
    "codex": {"writable": False, "type": "not-applicable", "url_keys": ("url",), "headers": "refuse", "user_keys": "keep"},
}
