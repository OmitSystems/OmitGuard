from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, MutableMapping

from omit_guard.wrap.errors import ConfigError
from omit_guard.wrap.types import Entry, Server, WrapPlan

_BOM = b"\xef\xbb\xbf"
_BOM_CHAR = "\ufeff"
_WS = " \t\r\n"
_DECODER = json.JSONDecoder()
_UNWRAPPABLE = ConfigError("unwrappable here")


def _at(text: str, i: int, ch: str) -> bool:
    return i < len(text) and text[i] == ch


def _skip_ws(text: str, i: int) -> int:
    while i < len(text) and text[i] in _WS:
        i += 1
    return i


def _decode(text: str, i: int) -> tuple[Any, int]:
    try:
        return _DECODER.raw_decode(text, i)
    except ValueError as exc:
        raise ConfigError("unwrappable here") from exc


def _scan_value(text: str, i: int, path: tuple[str, ...], spans: list) -> tuple[Any, int]:
    i = _skip_ws(text, i)
    if i >= len(text):
        raise _UNWRAPPABLE
    if text[i] == "{":
        return _scan_object(text, i, path, spans)
    if text[i] == "[":
        return _scan_array(text, i, path, spans)
    return _decode(text, i)


def _scan_object(text: str, i: int, path: tuple[str, ...], spans: list) -> tuple[dict[str, Any], int]:
    i = _skip_ws(text, i + 1)
    obj: dict[str, Any] = {}
    seen: set[str] = set()
    if _at(text, i, "}"):
        return obj, i + 1
    while True:
        if not _at(text, i, '"'):
            raise _UNWRAPPABLE
        key, i = _decode(text, i)
        if key in seen:
            raise _UNWRAPPABLE
        seen.add(key)
        i = _skip_ws(text, i)
        if not _at(text, i, ":"):
            raise _UNWRAPPABLE
        child_path = path + (key,)
        value, vend = _scan_value(text, i + 1, child_path, spans)
        if path == ("mcpServers",):
            spans.append((key, _skip_ws(text, i + 1), vend, value))
        obj[key] = value
        i = _skip_ws(text, vend)
        if _at(text, i, ","):
            i = _skip_ws(text, i + 1)
            continue
        if _at(text, i, "}"):
            return obj, i + 1
        raise _UNWRAPPABLE


def _scan_array(text: str, i: int, path: tuple[str, ...], spans: list) -> tuple[list[Any], int]:
    i = _skip_ws(text, i + 1)
    values: list[Any] = []
    if _at(text, i, "]"):
        return values, i + 1
    while True:
        value, vend = _scan_value(text, i, path, spans)
        values.append(value)
        i = _skip_ws(text, vend)
        if _at(text, i, ","):
            i = _skip_ws(text, i + 1)
            continue
        if _at(text, i, "]"):
            return values, i + 1
        raise _UNWRAPPABLE


class JsonConfig:
    def __init__(
        self, host: str, path: Path, scope: str, expected_root: Path, *,
        stdio_write: bool, url_write: bool = False,
        header_env_documented: bool = False,
        originals: MutableMapping[str, str] | None = None,
    ) -> None:
        self.host = host
        self.path = Path(path)
        self.scope = scope
        self.expected_root = Path(expected_root)
        self.stdio_write = stdio_write
        self.url_write = url_write
        self.header_env_documented = header_env_documented
        self.originals: MutableMapping[str, str] = originals if originals is not None else {}
        self.file_sha256_before = ""
        self.mtime_ns = 0
        self._bom = False
        self._text = ""
        self._spans: dict[str, tuple[int, int]] = {}
        self._current: dict[str, str] = {}

    def load(self) -> bytes:
        if not self.path.resolve().is_relative_to(self.expected_root.resolve()):
            raise ConfigError("config path outside expected directory")
        try:
            data = self.path.read_bytes()
            self.mtime_ns = self.path.stat().st_mtime_ns
            text = data.decode("utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigError("unreadable") from exc
        self.file_sha256_before = hashlib.sha256(data).hexdigest()
        self._bom = text.startswith(_BOM_CHAR)
        if self._bom:
            text = text[1:]
        spans: list = []
        value, end = _scan_value(text, 0, (), spans)
        if _skip_ws(text, end) != len(text) or not isinstance(value, dict):
            raise _UNWRAPPABLE
        self._text = text
        self._spans = {key: (start, stop) for key, start, stop, _ in spans}
        self._current = {key: text[start:stop] for key, start, stop, _ in spans}
        return data

    def servers(self) -> list[Server]:
        found: list[Server] = []
        for name, (start, stop) in self._spans.items():
            entry = json.loads(self._current[name])
            if entry is None:
                continue
            if not isinstance(entry, dict):
                raise _UNWRAPPABLE
            kind = self._kind(entry)
            writable = self.stdio_write if kind == "stdio" else self.url_write
            found.append(Server(self.host, self.path, name, kind, self.scope, entry, writable, self._text[start:stop], self.header_env_documented))
        return found

    @staticmethod
    def _kind(entry: Entry) -> str:
        if isinstance(entry.get("command"), str):
            return "stdio"
        if any(isinstance(entry.get(key), str) for key in ("url", "serverUrl")):
            return "url"
        if isinstance(entry.get("type"), str) and entry["type"].lower() in {"http", "streamable-http"}:
            return "url"
        raise _UNWRAPPABLE

    def wrap(self, name: str, plan: WrapPlan) -> None:
        start, stop = self._spans[name]
        self._replace(name, start, stop, self._serialize(start, stop, plan.entry))

    def unwrap(self, name: str) -> None:
        start, stop = self._spans[name]
        self._replace(name, start, stop, self.originals[name])

    def dump(self) -> bytes:
        data = self._text.encode("utf-8")
        return _BOM + data if self._bom else data

    def entry_sha256(self, name: str) -> str:
        return hashlib.sha256(self._current[name].encode("utf-8")).hexdigest()

    def _serialize(self, start: int, stop: int, entry: Entry) -> str:
        span = self._text[start:stop]
        if "\n" not in span:
            return json.dumps(entry, ensure_ascii=False, separators=(", ", ": "))
        column = start - (self._text.rfind("\n", 0, start) + 1)
        cont = span.split("\n", 2)[1]
        rel = max(len(cont) - len(cont.lstrip()) - column, 1)
        dumped = json.dumps(entry, ensure_ascii=False, indent=rel)
        return dumped.replace("\n", ("\r\n" if "\r\n" in self._text else "\n") + " " * column)

    def _replace(self, name: str, start: int, stop: int, replacement: str) -> None:
        self._text = self._text[:start] + replacement + self._text[stop:]
        delta = len(replacement) - (stop - start)
        for key, (other_start, other_stop) in self._spans.items():
            if key != name and other_start >= stop:
                self._spans[key] = (other_start + delta, other_stop + delta)
        self._spans[name] = (start, start + len(replacement))
        self._current[name] = replacement
