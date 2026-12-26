from __future__ import annotations

import json
from pathlib import Path

from omit_guard.wrap.json_config import JsonConfig
from omit_guard.wrap.types import Entry


class CopilotConfig(JsonConfig):
    def __init__(self, path: Path, expected_root: Path, scope: str, writable: bool) -> None:
        super().__init__("copilot-cli", path, scope, expected_root, stdio_write=writable, url_write=False)

    def _serialize(self, start: int, stop: int, entry: Entry) -> str:
        span = self._text[start:stop]
        if "\n" not in span and _is_compact(span):
            return json.dumps(entry, ensure_ascii=False, separators=(",", ":"))
        return super()._serialize(start, stop, entry)


def _is_compact(span: str) -> bool:
    try:
        return span == json.dumps(json.loads(span), ensure_ascii=False, separators=(",", ":"))
    except ValueError:
        return False


def configs(home: Path, cwd: Path) -> list[CopilotConfig]:
    home = Path(home)
    cwd = Path(cwd)
    found: list[CopilotConfig] = []
    user = home / ".copilot" / "mcp-config.json"
    if user.is_file():
        found.append(CopilotConfig(user, home, "user", True))
    for name in (".mcp.json", Path(".github") / "mcp.json"):
        path = cwd / name
        if path.is_file():
            found.append(CopilotConfig(path, cwd, "project", True))
    found.extend(_plugin_configs(home))
    return found


def _plugin_configs(home: Path) -> list[CopilotConfig]:
    root = home / ".copilot" / "installed-plugins"
    if not root.is_dir():
        return []
    found: list[CopilotConfig] = []
    marketplaces = sorted(entry for entry in root.iterdir() if entry.is_dir())
    for marketplace in marketplaces:
        plugins = sorted(entry for entry in marketplace.iterdir() if entry.is_dir())
        for plugin in plugins:
            for name in ("mcp.json", ".mcp.json"):
                path = plugin / name
                if path.is_file():
                    found.append(CopilotConfig(path, plugin, "plugin", False))
    return found
