from omit_guard.wrap import (
    DENIED_HEADERS,
    PROXY_MODULE,
    STDIO_WRITE_HOSTS,
    URL_ENTRY_RULES,
    URL_WRITE_HOSTS,
    BackupRecord,
    Server,
    WrapPlan,
)


def test_backup_record_has_frozen_fields():
    record = BackupRecord("codex", "/work/config.toml", "data", '{"command":"node"}', "a" * 64, "b" * 64, "/data/backup.orig")
    assert set(record.to_dict()) == {"host", "path", "server", "original_entry_bytes", "wrapped_entry_sha256", "file_sha256_before", "backup_file", "consumed"}
    assert record.to_dict()["original_entry_bytes"] == '{"command":"node"}'
    assert record.to_dict()["consumed"] is False
    assert BackupRecord.from_dict(record.to_dict()) == record


def test_stdio_wrap_plan_uses_module_form(tmp_path):
    server = Server("claude-code", tmp_path / ".mcp.json", "data", "stdio", "project", {"command": "node", "args": ["s.js"], "env": {}}, True, '{"command":"node"}')
    plan = WrapPlan(server, {"command": "C:/Python311/python.exe", "args": ["-m", "omit_guard.proxy", "--host", "claude-code", "--", "node", "s.js"], "env": {}})
    assert plan.entry["args"] == ["-m", PROXY_MODULE, "--host", "claude-code", "--", "node", "s.js"]
    assert plan.entry["env"] == {}


def test_denied_headers_and_write_hosts_are_frozen():
    assert "mcp-session-id" in DENIED_HEADERS and "cookie" in DENIED_HEADERS
    assert URL_WRITE_HOSTS == {"antigravity"}
    assert "hermes" not in STDIO_WRITE_HOSTS and "claude-desktop" not in STDIO_WRITE_HOSTS


def test_url_entry_shapes_are_frozen_per_host():
    assert URL_ENTRY_RULES["antigravity"]["headers"] == "header-env"
    assert URL_ENTRY_RULES["antigravity"]["variables"] == "refuse"
    assert URL_ENTRY_RULES["copilot-cli"]["type"] == "local"
    assert URL_ENTRY_RULES["codex"]["headers"] == "refuse"
    assert [host for host, rule in URL_ENTRY_RULES.items() if rule["writable"]] == ["antigravity"]
