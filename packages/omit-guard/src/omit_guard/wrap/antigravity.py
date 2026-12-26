from __future__ import annotations

from pathlib import Path

from omit_guard.wrap.json_config import JsonConfig


class AntigravityConfig(JsonConfig):
    def __init__(self, path: Path, expected_root: Path, scope: str, writable: bool) -> None:
        super().__init__("antigravity", path, scope, expected_root, stdio_write=writable, url_write=writable, header_env_documented=False)


def configs(home: Path, cwd: Path) -> list[AntigravityConfig]:
    home = Path(home)
    cwd = Path(cwd)
    found: list[AntigravityConfig] = []
    global_path = home / ".gemini" / "config" / "mcp_config.json"
    if global_path.is_file():
        found.append(AntigravityConfig(global_path, home, "global", True))
    workspace = cwd / ".agents" / "mcp_config.json"
    if workspace.is_file():
        found.append(AntigravityConfig(workspace, cwd, "workspace", True))
    found.extend(_plugin_configs(home / ".gemini" / "config" / "plugins"))
    found.extend(_plugin_configs(cwd / ".agents" / "plugins"))
    return found


def _plugin_configs(root: Path) -> list[AntigravityConfig]:
    if not root.is_dir():
        return []
    found: list[AntigravityConfig] = []
    for plugin in sorted(entry for entry in root.iterdir() if entry.is_dir()):
        path = plugin / "mcp_config.json"
        if path.is_file():
            found.append(AntigravityConfig(path, plugin, "plugin", False))
    return found
