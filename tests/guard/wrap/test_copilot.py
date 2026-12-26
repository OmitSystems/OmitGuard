import omit_guard.wrap.discover as discover
from omit_guard.wrap.copilot import CopilotConfig
from omit_guard.wrap.plan import plan_for
from omit_guard.wrap.types import WrapPlan


def test_all_documented_scopes_and_plugin_copy_are_listed(tmp_path):
    home = tmp_path / "home"
    project = tmp_path / "project"
    plugin = home / ".copilot" / "installed-plugins" / "market" / "plug"
    for directory in (home / ".copilot", project / ".github", plugin):
        directory.mkdir(parents=True, exist_ok=True)
    (home / ".copilot" / "mcp-config.json").write_text('{"mcpServers":{"data":{"type":"local","command":"user","args":[]}}}', encoding="utf-8")
    (project / ".github" / "mcp.json").write_text('{"mcpServers":{"data":{"type":"local","command":"project","args":[]}}}', encoding="utf-8")
    (plugin / "mcp.json").write_text('{"mcpServers":{"data":{"type":"local","command":"plugin","args":[]}}}', encoding="utf-8")
    (project / ".vscode").mkdir()
    (project / ".vscode" / "mcp.json").write_text('{"mcpServers":{"ignored":{"command":"bad","args":[]}}}', encoding="utf-8")
    found = discover.discover(home, project)
    assert [(f.scope, f.server.entry["command"]) for f in found] == [("user", "user"), ("project", "project"), ("plugin", "plugin")]
    assert "ignored" not in {f.name for f in found}
    assert found[-1].reason == "possible bypass" and not found[-1].server.writable


def test_http_is_report_only(tmp_path):
    path = tmp_path / "mcp-config.json"
    path.write_text('{"mcpServers":{"remote":{"type":"http","url":"https://e.test/mcp","tools":["*"]}}}', encoding="utf-8")
    cfg = CopilotConfig(path, tmp_path, "user", True)
    cfg.load()
    server = cfg.servers()[0]
    assert server.kind == "url" and not server.writable
    assert plan_for(server) is None


def test_stdio_wrap_keeps_tools_and_env(tmp_path):
    path = tmp_path / "mcp-config.json"
    original = b'{"mcpServers":{"data":{"type":"local","command":"node","args":[],"tools":["*"],"env":{"X":"1"}}}}'
    path.write_bytes(original)
    cfg = CopilotConfig(path, tmp_path, "user", True)
    cfg.load()
    server = cfg.servers()[0]
    plan = WrapPlan(server, {**server.entry, "command": "C:/Python311/python.exe", "args": ["-m", "omit_guard.proxy", "--host", "copilot-cli", "--", "node"]})
    cfg.wrap("data", plan)
    assert b'"tools":["*"]' in cfg.dump() and b'"env":{"X":"1"}' in cfg.dump()
    cfg.originals["data"] = server.original_entry_bytes
    cfg.unwrap("data")
    assert cfg.dump() == original
