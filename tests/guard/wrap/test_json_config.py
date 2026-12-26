import pytest

from omit_guard.wrap import Server, WrapPlan
from omit_guard.wrap.errors import ConfigError
from omit_guard.wrap.json_config import JsonConfig


def test_wrap_unwrap_restores_crlf_bom_and_unrelated_text(tmp_path):
    path = tmp_path / ".mcp.json"
    original = b'\xef\xbb\xbf{\r\n  "mcpServers": {\r\n    "data": {"command": "node", "args": ["s.js"], "env": {"KEEP": "one"}}\r\n  },\r\n  "unrelated": [1,  2]\r\n}\r\n'
    path.write_bytes(original)
    cfg = JsonConfig("claude-code", path, "project", tmp_path, stdio_write=True)
    cfg.load()
    server = cfg.servers()[0]
    plan = WrapPlan(server, {**server.entry, "command": "C:/Python311/python.exe", "args": ["-m", "omit_guard.proxy", "--host", "claude-code", "--", "node", "s.js"]})
    cfg.wrap("data", plan)
    wrapped = cfg.dump()
    assert b'\r\n' in wrapped and wrapped.startswith(b"\xef\xbb\xbf")
    assert b'"unrelated": [1,  2]' in wrapped and b'"KEEP": "one"' in wrapped
    cfg.originals["data"] = server.original_entry_bytes
    cfg.unwrap("data")
    assert cfg.dump() == original


def test_nested_same_name_is_not_the_server_span(tmp_path):
    path = tmp_path / ".mcp.json"
    path.write_text('{"mcpServers":{"data":{"command":"node","args":[],"nested":{"data":{"command":"bad"}}}}}', encoding="utf-8")
    cfg = JsonConfig("claude-code", path, "project", tmp_path, stdio_write=True)
    cfg.load()
    assert cfg.servers()[0].entry["nested"]["data"]["command"] == "bad"
    assert cfg.servers()[0].original_entry_bytes.startswith('{"command":"node"')


@pytest.mark.parametrize("raw", ['{"mcpServers":{/*x*/}}', '{"mcpServers":{"x":{"command":"a",}}}', '{"mcpServers":{"x":{"command":"a"},"x":{"command":"b"}}}'])
def test_ambiguous_or_nonplain_json_is_unwrappable(tmp_path, raw):
    path = tmp_path / ".mcp.json"
    path.write_text(raw, encoding="utf-8")
    cfg = JsonConfig("claude-code", path, "project", tmp_path, stdio_write=True)
    with pytest.raises(ConfigError) as caught:
        cfg.load()
    assert caught.value.reason == "unwrappable here"


def test_null_server_entry_is_skipped(tmp_path):
    from omit_guard.wrap.claude_code import ClaudeUserConfig
    from omit_guard.wrap.discover import config_for_path

    path = tmp_path / ".claude.json"
    path.write_bytes(b'{"mcpServers":{"gone":null,"data":{"command":"node"}}}')
    for cfg in (config_for_path("claude-code", path), ClaudeUserConfig(path, tmp_path)):
        cfg.load()
        assert [server.name for server in cfg.servers()] == ["data"]
