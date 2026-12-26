from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path
from typing import MutableMapping

from omit_guard.wrap.backup import load_index
from omit_guard.wrap.errors import ConfigError
from omit_guard.wrap.json_config import JsonConfig
from omit_guard.wrap.plan import refusal_for
from omit_guard.wrap.types import (
    HOST_PATTERN,
    PROXY_MODULE,
    Found,
    HostConfig,
    Server,
    State,
)

_UNWRAPPABLE = "unwrappable here"

_JSON_HOSTS = {
    "claude-code": {"stdio_write": True, "url_write": False},
    "copilot-cli": {"stdio_write": True, "url_write": False},
    "antigravity": {"stdio_write": True, "url_write": True},
}


def _claude_code(home: Path, cwd: Path) -> list[HostConfig]:
    try:
        from omit_guard.wrap.claude_code import configs
    except ModuleNotFoundError:
        # a host module that has not landed yet contributes no configs
        return []

    return configs(home, cwd)


def _copilot(home: Path, cwd: Path) -> list[HostConfig]:
    try:
        from omit_guard.wrap.copilot import configs
    except ModuleNotFoundError:
        return []

    return configs(home, cwd)


def _antigravity(home: Path, cwd: Path) -> list[HostConfig]:
    try:
        from omit_guard.wrap.antigravity import configs
    except ModuleNotFoundError:
        return []

    return configs(home, cwd)


def _codex(home: Path, cwd: Path) -> list[HostConfig]:
    try:
        from omit_guard.wrap.codex import configs
    except ModuleNotFoundError:
        return []

    return configs(home, cwd)


# factories import host modules lazily so each host can land independently
CONFIG_FACTORIES: tuple[Callable[[Path, Path], list[HostConfig]], ...] = (
    _claude_code,
    _copilot,
    _antigravity,
    _codex,
)


def discover(home: Path, cwd: Path) -> list[Found]:
    return _discover_configs(home, cwd)


def classify(server: Server, declined: set[tuple[str, str, str]]) -> tuple[State, str | None]:
    form = _form_state(server.entry)
    if form == "wrapped":
        return "wrapped", "already wrapped"
    if form == "own":
        return "own", None
    if (server.host, str(server.path), server.name) in declined:
        return "declined", "declined"
    if not server.writable:
        if server.scope == "plugin":
            return "unwrapped", "possible bypass"
        if server.kind == "url":
            return "unwrapped", "url server, report only"
        return "unwrapped", "wrap by hand"
    refusal = refusal_for(server)
    if refusal is not None:
        return "unwrapped", refusal
    return "unwrapped", None


def config_for_path(host: str, path: Path, originals: MutableMapping[str, str] | None = None) -> HostConfig:
    target = Path(path)
    if re.fullmatch(HOST_PATTERN, host) is None or (host != "codex" and host not in _JSON_HOSTS):
        raise ConfigError("unsupported host")
    if host == "codex":
        from omit_guard.wrap.codex import CodexConfig

        return CodexConfig(target, target.parent, originals=originals)
    return JsonConfig(host, target, "user", target.parent, originals=originals, **_JSON_HOSTS[host])


def _form_state(entry: dict) -> str | None:
    command = entry.get("command")
    args = entry.get("args")
    if not isinstance(command, str) or not command:
        return None
    if not isinstance(args, list) or not all(isinstance(item, str) for item in args):
        return None
    if Path(command).name.lower() in ("omit-guard", "omit-guard.exe"):
        if args and args[0] == "proxy":
            return "wrapped"
        if args and args[0] == "serve":
            return "own"
    for index in range(len(args) - 1):
        if (args[index], args[index + 1]) in (("-m", PROXY_MODULE), ("omit_guard.cli", "proxy")):
            return "wrapped"
    return None


def _discover_configs(home: Path, cwd: Path) -> list[Found]:
    found: list[Found] = []
    declined: dict[str, set[tuple[str, str, str]]] = {}
    seen: set[Path] = set()
    for factory in CONFIG_FACTORIES:
        for cfg in factory(home, cwd):
            real = cfg.path.resolve()
            if real in seen:
                continue
            seen.add(real)
            triples = declined.setdefault(cfg.host, _declined_triples(cfg.host))
            try:
                cfg.load()
                servers = cfg.servers()
            except ConfigError as caught:
                found.append(_problem_found(cfg, caught.reason))
                continue
            except OSError:
                found.append(_problem_found(cfg, "unreadable"))
                continue
            for server in servers:
                state, reason = classify(server, triples)
                found.append(Found(server, cfg.host, cfg.path, cfg.scope, server.name, server.kind, state, reason, cfg))
    return found


def _declined_triples(host: str) -> set[tuple[str, str, str]]:
    return {(record.host, record.path, record.server) for record in load_index(host).declined}


def _problem_found(cfg: HostConfig, reason: str) -> Found:
    state: State = "unwrapped" if reason == _UNWRAPPABLE else "unreadable"
    return Found(None, cfg.host, cfg.path, cfg.scope, "", "unknown", state, reason)
