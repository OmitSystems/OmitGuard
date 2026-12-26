import os
import json

import pytest

import omit_guard.wrap.discover as discover
from omit_guard.wrap.antigravity import AntigravityConfig
from omit_guard.wrap.plan import plan_for, refusal_for

INTERPRETER = "C:/Python311/python.exe" if os.name == "nt" else "/usr/bin/python3"


def test_global_workspace_and_plugin_copies(tmp_path):
    home = tmp_path / "home"
    cwd = tmp_path / "work"
    plugin = home / ".gemini" / "config" / "plugins" / "p"
    for directory in (home / ".gemini" / "config", cwd / ".agents", plugin):
        directory.mkdir(parents=True, exist_ok=True)
    (home / ".gemini" / "config" / "mcp_config.json").write_text('{"mcpServers":{"data":{"command":"global","args":[]}}}', encoding="utf-8")
    (cwd / ".agents" / "mcp_config.json").write_text('{"mcpServers":{"data":{"command":"workspace","args":[]}}}', encoding="utf-8")
    (plugin / "mcp_config.json").write_text('{"mcpServers":{"data":{"command":"plugin","args":[]}}}', encoding="utf-8")
    found = discover.discover(home, cwd)
    assert [(f.scope, f.server.entry["command"]) for f in found] == [("global", "global"), ("workspace", "workspace"), ("plugin", "plugin")]
    assert [f.server.writable for f in found] == [True, True, False]
    assert found[-1].reason == "possible bypass"


def test_headerless_url_wrap_has_exact_antigravity_shape(tmp_path, monkeypatch):
    import omit_guard.install

    monkeypatch.setattr(omit_guard.install, "persistent_interpreter", lambda: INTERPRETER)
    path = tmp_path / "mcp_config.json"
    original = b'{"mcpServers":{"remote":{"type":"http","serverUrl":"https://e.test/mcp","env":{"KEEP":"1"},"cwd":"/keep"}}}'
    path.write_bytes(original)
    cfg = AntigravityConfig(path, tmp_path, "global", True)
    cfg.load()
    plan = plan_for(cfg.servers()[0])
    assert plan.entry == {"command": INTERPRETER, "args": ["-P", "-m", "omit_guard.proxy", "--host", "antigravity", "--url", "https://e.test/mcp"], "env": {"KEEP": "1"}, "cwd": "/keep"}
    cfg.wrap("remote", plan)
    cfg.originals["remote"] = plan.server.original_entry_bytes
    cfg.unwrap("remote")
    assert cfg.dump() == original


@pytest.mark.parametrize("extra,reason", [({"oauth": {}}, "oauth, not supported"), ({"variables": {"X": "x"}}, "variables, not supported"), ({"headers": {"X": "literal"}}, "move header X to an env var"), ({"headers": {"X": "${X_VAR}"}}, "header expansion not verified")])
def test_url_refusals_are_fixed_and_safe(tmp_path, extra, reason):
    path = tmp_path / "mcp_config.json"
    path.write_text(json.dumps({"mcpServers": {"remote": {"url": "https://e.test/mcp", **extra}}}), encoding="utf-8")
    cfg = AntigravityConfig(path, tmp_path, "global", True)
    cfg.load()
    assert refusal_for(cfg.servers()[0]) == reason
