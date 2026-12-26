from __future__ import annotations

import re
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from omit_guard.wrap.backup import ensure_backup, load_index, run_lock, save_index
from omit_guard.wrap.discover import config_for_path
from omit_guard.wrap.errors import ConfigError
from omit_guard.wrap.types import HOST_PATTERN, BackupRecord, HostConfig
from omit_guard.wrap.write import ConfigChanged, write_guarded

REFUSAL_TEXT = "wrapped entry changed, unwrap refused"

_KNOWN_HOSTS = ("claude-code", "copilot-cli", "antigravity", "codex")

_FAILURES = (ConfigError, ConfigChanged, OSError)


def unwrap(host: str | None, server: str | None) -> int:
    if host is not None and re.fullmatch(HOST_PATTERN, host) is None:
        raise ConfigError("unsupported host")
    records: list[BackupRecord] = []
    for known in _KNOWN_HOSTS:
        if host is not None and known != host:
            continue
        records.extend(record for record in load_index(known).records if not record.consumed)
    if server is not None:
        records = [record for record in records if record.server == server]
    if not records:
        return 0
    with run_lock(sorted({record.host for record in records})):
        return restore_records(records)


def restore_records(records: Sequence[BackupRecord]) -> int:
    grouped: dict[tuple[str, Path], list[BackupRecord]] = {}
    for record in records:
        grouped.setdefault((record.host, Path(record.path).resolve()), []).append(record)
    failed = False
    for (host, path), file_records in grouped.items():
        try:
            cfg, data = _validate(host, path, file_records)
        except _FAILURES:
            print(REFUSAL_TEXT, file=sys.stderr)
            failed = True
            continue
        try:
            for record in file_records:
                cfg.unwrap(record.server)
            new_bytes = cfg.dump()
            ensure_backup(cfg.host, cfg.path, data)
            write_guarded(cfg, new_bytes)
        except _FAILURES:
            print(REFUSAL_TEXT, file=sys.stderr)
            failed = True
            continue
        _mark_consumed({(host, path): file_records})
    return 1 if failed else 0


def _validate(host: str, path: Path, file_records: list[BackupRecord]) -> tuple[HostConfig, bytes]:
    cfg = config_for_path(
        host,
        path,
        originals={record.server: record.original_entry_bytes for record in file_records},
    )
    data = cfg.load()
    for record in file_records:
        if cfg.entry_sha256(record.server) != record.wrapped_entry_sha256:
            raise ConfigError(REFUSAL_TEXT)
    return cfg, data


def _mark_consumed(grouped: dict[tuple[str, Path], list[BackupRecord]]) -> None:
    keys = {
        (record.host, record.path, record.server, record.wrapped_entry_sha256)
        for file_records in grouped.values()
        for record in file_records
    }
    for host in sorted({host for host, _ in grouped}):
        index = load_index(host)
        index.records = [
            replace(record, consumed=True)
            if (record.host, record.path, record.server, record.wrapped_entry_sha256) in keys
            else record
            for record in index.records
        ]
        save_index(host, index)
