import omit_guard.wrap.discover as discover
from omit_guard.wrap.claude_code import ClaudeCodeConfig
from omit_guard.wrap.types import WrapPlan


def test_project_stdio_is_writable_and_url_is_report_only(tmp_path, monkeypatch):
    project = tmp_path / "project"
    project.mkdir()
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    (project / ".mcp.json").write_text('{"mcpServers":{"local":{"command":"node","args":[]},"remote":{"url":"https://e.test/mcp"}}}', encoding="utf-8")
    found = discover.discover(tmp_path / "home", tmp_path)
    states = {f.name: (f.server.writable, f.reason) for f in found}
    assert states["local"] == (True, None)
    assert states["remote"] == (False, "url server, report only")


def test_user_and_per_project_copies_are_read_only(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    (home / ".claude.json").write_text('{"mcpServers":{"data":{"command":"one","args":[]}},"projects":{"x":{"mcpServers":{"data":{"command":"two","args":[]}}}}}', encoding="utf-8")
    found = discover.discover(home, tmp_path / "cwd")
    assert [(f.scope, f.server.entry["command"]) for f in found] == [("user", "one"), ("user-project", "two")]
    assert all(not f.server.writable and f.reason == "wrap by hand" for f in found)


def test_project_wrap_unwrap_preserves_unrelated_keys(tmp_path, monkeypatch):
    path = tmp_path / ".mcp.json"
    original = b'{"mcpServers":{"data":{"env":{"X":"1"},"args":[],"command":"node"}},"other":true}'
    path.write_bytes(original)
    cfg = ClaudeCodeConfig(path, tmp_path)
    cfg.load()
    server = cfg.servers()[0]
    plan = WrapPlan(server, {**server.entry, "command": "C:/Python311/python.exe", "args": ["-m", "omit_guard.proxy", "--host", "claude-code", "--", "node"]})
    cfg.wrap("data", plan)
    assert b'"other":true' in cfg.dump() and b'"env":{"X":"1"}' in cfg.dump()
    cfg.originals["data"] = server.original_entry_bytes
    cfg.unwrap("data")
    assert cfg.dump() == original
