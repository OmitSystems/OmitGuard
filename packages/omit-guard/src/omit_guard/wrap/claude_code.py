from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Iterator
from pathlib import Path

from omit_guard.wrap.errors import ConfigError
from omit_guard.wrap.json_config import JsonConfig
from omit_guard.wrap.types import Entry, Server


class ClaudeCodeConfig(JsonConfig):
    def __init__(self, path: Path, expected_root: Path) -> None:
        super().__init__("claude-code", path, "project", expected_root, stdio_write=True, url_write=False)

    def _serialize(self, start: int, stop: int, entry: Entry) -> str:
        span = self._text[start:stop]
        if "\n" not in span and _is_compact(span):
            return json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
        return super()._serialize(start, stop, entry)


class ClaudeUserConfig(JsonConfig):
    def __init__(self, path: Path, expected_root: Path) -> None:
        super().__init__("claude-code", path, "user", expected_root, stdio_write=False, url_write=False)
        self._entries: list[tuple[str, str, str, Entry]] = []

    def load(self) -> bytes:
        if not self.path.resolve().is_relative_to(self.expected_root.resolve()):
            raise ConfigError("config path outside expected directory")
        try:
            data = self.path.read_bytes()
            self.mtime_ns = self.path.stat().st_mtime_ns
            text = data.decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigError("unreadable") from exc
        if text.startswith("\ufeff"):
            text = text[1:]
        self.file_sha256_before = hashlib.sha256(data).hexdigest()
        self._entries = self._collect(self._parse(text))
        return data

    @staticmethod
    def _parse(text: str) -> dict:
        try:
            value = json.loads(text)
        except ValueError as exc:
            raise ConfigError("unwrappable here") from exc
        if not isinstance(value, dict):
            raise ConfigError("unwrappable here")
        return value

    @staticmethod
    def _collect(value: dict) -> list[tuple[str, str, str, Entry]]:
        entries: list[tuple[str, str, str, Entry]] = []
        top = value.get("mcpServers")
        if isinstance(top, dict):
            entries.extend(_entry(name, item, "user") for name, item in top.items() if item is not None)
        projects = value.get("projects")
        if isinstance(projects, dict):
            for project_value in projects.values():
                servers = project_value.get("mcpServers") if isinstance(project_value, dict) else None
                if isinstance(servers, dict):
                    entries.extend(_entry(name, item, "user-project") for name, item in servers.items() if item is not None)
        return entries

    def servers(self) -> Iterator[Server]:
        def iterate() -> Iterator[Server]:
            # discover reads config scope per yielded server, so the scope follows each entry
            for name, scope, kind, entry in self._entries:
                self.scope = scope
                yield Server(self.host, self.path, name, kind, scope, entry, False, json.dumps(entry, ensure_ascii=False, separators=(",", ":")), self.header_env_documented)

        return iterate()


def _entry(name: str, item: object, scope: str) -> tuple[str, str, str, Entry]:
    if not isinstance(item, dict):
        raise ConfigError("unwrappable here")
    return name, scope, JsonConfig._kind(item), item


def _is_compact(span: str) -> bool:
    try:
        return span == json.dumps(json.loads(span), ensure_ascii=False, separators=(",", ":"))
    except ValueError:
        return False


def configs(home: Path, cwd: Path) -> list[JsonConfig]:
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or cwd)
    project = ClaudeCodeConfig(root / ".mcp.json", root)
    user = ClaudeUserConfig(Path(home) / ".claude.json", Path(home))
    return [cfg for cfg in (project, user) if cfg.path.is_file()]
