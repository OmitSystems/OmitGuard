from __future__ import annotations

import hashlib
import json
import re
import tomllib
from pathlib import Path
from typing import MutableMapping

from omit_guard.wrap.errors import ConfigError
from omit_guard.wrap.types import Server, WrapPlan

_BOM = b"\xef\xbb\xbf"
_KEY = re.compile(r"[ \t]*([A-Za-z0-9_-]+)[ \t]*=[ \t]*")
_SIMPLE = re.compile(r"\[mcp_servers\.([A-Za-z0-9_-]+)\]")


def _unwrappable() -> ConfigError:
    return ConfigError("unwrappable here")


def _header_name(stripped: str) -> str | None:
    if stripped.startswith("[["):
        if stripped.startswith("[[mcp_servers"):
            raise _unwrappable()
        return None
    head = stripped[: stripped.find("]") + 1]
    match = _SIMPLE.fullmatch(head)
    if match is not None:
        return match.group(1)
    if head.startswith("[mcp_servers."):
        raise _unwrappable()
    return None


def _value_len(value: str) -> int:
    depth = 0
    quote = ""
    i = 0
    while i < len(value):
        ch = value[i]
        if quote:
            if ch == "\\":
                i += 2
                continue
            if ch == quote:
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch in "[{]}":
            depth += 1 if ch in "[{" else -1
        elif ch == "#" and depth == 0:
            break
        i += 1
    return len(value[:i].rstrip())


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def _toml_array(values: list[str]) -> str:
    return "[" + ", ".join(_toml_string(item) for item in values) + "]"


class CodexConfig:
    def __init__(self, path: Path, expected_root: Path, scope: str = "user", writable: bool = True, originals: MutableMapping[str, str] | None = None) -> None:
        self.host = "codex"
        self.path = Path(path)
        self.expected_root = Path(expected_root)
        self.scope = scope
        self.stdio_write = writable
        self.url_write = False
        self.originals: MutableMapping[str, str] = originals if originals is not None else {}
        self.file_sha256_before = ""
        self.mtime_ns = 0
        self._bom = False
        self._text = ""
        self._doc: dict = {}
        self._tables: dict[str, dict] = {}
        self._current: dict[str, str] = {}

    def load(self) -> bytes:
        if not self.path.resolve().is_relative_to(self.expected_root.resolve()):
            raise ConfigError("config path outside expected directory")
        try:
            data = self.path.read_bytes()
            self.mtime_ns = self.path.stat().st_mtime_ns
            text = data.decode("utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            raise ConfigError("unreadable") from exc
        self._bom = data.startswith(_BOM)
        self.file_sha256_before = hashlib.sha256(data).hexdigest()
        try:
            self._doc = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise _unwrappable() from exc
        self._text = text
        self._scan(text)
        servers = self._doc.get("mcp_servers", {})
        if not isinstance(servers, dict) or set(servers) != set(self._tables):
            raise _unwrappable()
        return data

    def servers(self) -> list[Server]:
        found: list[Server] = []
        for name, table in self._tables.items():
            entry = self._doc.get("mcp_servers", {}).get(name)
            if not isinstance(entry, dict):
                raise _unwrappable()
            kind = self._kind(entry)
            found.append(Server(self.host, self.path, name, kind, self.scope, entry, self.stdio_write if kind == "stdio" else self.url_write, table["text"]))
        return found

    @staticmethod
    def _kind(entry: dict) -> str:
        if isinstance(entry.get("command"), str):
            return "stdio"
        if isinstance(entry.get("url"), str):
            return "url"
        raise _unwrappable()

    def wrap(self, name: str, plan: WrapPlan) -> None:
        table = self._tables.get(name)
        if table is None or table["command"] is None or table["args"] is None:
            raise _unwrappable()
        edits = {"command": (table["command"], _toml_string(plan.entry["command"])), "args": (table["args"], _toml_array(plan.entry["args"]))}
        ordered = sorted(edits.items(), key=lambda item: item[1][0][0])
        new_text = table["text"]
        for key, (span, replacement) in reversed(ordered):
            start, stop = span
            new_text = new_text[:start] + replacement + new_text[stop:]
        candidate = self._text[: table["start"]] + new_text + self._text[table["stop"] :]
        try:
            proof = tomllib.loads(candidate)
        except tomllib.TOMLDecodeError as exc:
            raise _unwrappable() from exc
        if not self._proof_ok(name, proof, plan.entry):
            raise _unwrappable()
        spans: dict[str, tuple[int, int]] = {}
        shift = 0
        for key, (span, replacement) in ordered:
            start, stop = span
            spans[key] = (start + shift, start + shift + len(replacement))
            shift += len(replacement) - (stop - start)
        old_stop = table["stop"]
        self._text = candidate
        self._doc = proof
        table["stop"] = table["start"] + len(new_text)
        table["text"] = new_text
        table["command"] = spans["command"]
        table["args"] = spans["args"]
        self._current[name] = new_text
        self._shift_after(old_stop, len(new_text) - (old_stop - table["start"]))

    def unwrap(self, name: str) -> None:
        table = self._tables.get(name)
        if table is None or name not in self.originals:
            raise _unwrappable()
        start, stop = table["start"], table["stop"]
        original = self.originals[name]
        self._text = self._text[:start] + original + self._text[stop:]
        self._current[name] = original
        table["text"] = original
        self._shift_after(stop, len(original) - (stop - start))
        table["stop"] = start + len(original)
        self._doc = tomllib.loads(self._text)

    def dump(self) -> bytes:
        data = self._text.encode("utf-8")
        return _BOM + data if self._bom else data

    def entry_sha256(self, name: str) -> str:
        return hashlib.sha256(self._current[name].encode("utf-8")).hexdigest()

    def _proof_ok(self, name: str, proof: dict, planned: dict) -> bool:
        if self._without(self._doc, name) != self._without(proof, name):
            return False
        old = self._doc.get("mcp_servers", {}).get(name)
        new = proof.get("mcp_servers", {}).get(name)
        if not isinstance(old, dict) or not isinstance(new, dict) or old.keys() != new.keys():
            return False
        return all(new[key] == planned.get(key) for key in ("command", "args")) and all(new[key] == old[key] for key in old if key not in ("command", "args"))

    @staticmethod
    def _without(doc: dict, name: str) -> dict:
        out = dict(doc)
        servers = out.get("mcp_servers")
        if isinstance(servers, dict):
            out["mcp_servers"] = {key: value for key, value in servers.items() if key != name}
        return out

    def _shift_after(self, old_stop: int, delta: int) -> None:
        if delta:
            for other in self._tables.values():
                if other["start"] >= old_stop:
                    other["start"] += delta
                    other["stop"] += delta

    def _scan(self, text: str) -> None:
        tables: dict[str, dict] = {}
        current: dict | None = None
        body_end = 0
        offset = 0
        for line in text.splitlines(keepends=True):
            raw = line.rstrip("\r\n")
            stripped = raw.strip()
            if stripped.startswith("[") and "]" in stripped:
                if current is not None:
                    _close(current, text, body_end)
                    current = None
                name = _header_name(stripped)
                if name is not None:
                    if name in tables:
                        raise _unwrappable()
                    current = tables[name] = {"start": offset, "stop": 0, "text": "", "command": None, "args": None}
                    body_end = offset + len(raw)
            elif current is not None and stripped:
                body_end = offset + len(raw)
                if not stripped.startswith("#"):
                    _assignment(current, raw, offset)
            offset += len(line)
        if current is not None:
            _close(current, text, body_end)
        self._tables = tables
        self._current = {name: table["text"] for name, table in tables.items()}


def configs(home: Path, cwd: Path) -> list[CodexConfig]:
    home = Path(home)
    cwd = Path(cwd)
    found: list[CodexConfig] = []
    user = home / ".codex" / "config.toml"
    if user.is_file():
        found.append(CodexConfig(user, home, "user"))
    project = cwd / ".codex" / "config.toml"
    if project.is_file():
        found.append(CodexConfig(project, cwd, "project"))
    return found


def _close(table: dict, text: str, body_end: int) -> None:
    table["stop"] = body_end
    table["text"] = text[table["start"] : body_end]


def _assignment(table: dict, raw: str, offset: int) -> None:
    match = _KEY.match(raw)
    if match is None:
        raise _unwrappable()
    value_text = raw[match.end() :]
    try:
        tomllib.loads("k = " + value_text)
    except tomllib.TOMLDecodeError as exc:
        raise _unwrappable() from exc
    key = match.group(1)
    if key in ("command", "args"):
        start = offset + match.end() - table["start"]
        table[key] = (start, start + _value_len(value_text))
