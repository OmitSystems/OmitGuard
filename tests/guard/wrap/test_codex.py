import os
import pytest

from omit_guard.wrap.codex import CodexConfig
from omit_guard.wrap.errors import ConfigError
from omit_guard.wrap.plan import plan_for

INTERPRETER = "C:/Python311/python.exe" if os.name == "nt" else "/usr/bin/python3"


def test_toml_wrap_unwrap_preserves_user_keys_crlf_and_comments(tmp_path, monkeypatch):
    import omit_guard.install

    monkeypatch.setattr(omit_guard.install, "persistent_interpreter", lambda: INTERPRETER)
    path = tmp_path / "config.toml"
    original = b'\xef\xbb\xbf# keep\r\n[mcp_servers.data]\r\ncommand = "node"\r\nargs = ["s.js"]\r\nenv = { X = "1" }\r\nstartup_timeout_sec = 10\r\ntool_timeout_sec = 60\r\nenabled = true\r\n\r\n[other]\r\nvalue = [1,  2]\r\n'
    path.write_bytes(original)
    cfg = CodexConfig(path, tmp_path)
    cfg.load()
    plan = plan_for(cfg.servers()[0])
    assert "startup_timeout_sec may be too short for names" in plan.notes
    cfg.wrap("data", plan)
    wrapped = cfg.dump()
    assert b'startup_timeout_sec = 10' in wrapped and b'enabled = true' in wrapped
    assert wrapped.startswith(b'\xef\xbb\xbf# keep\r\n') and b'[other]\r\nvalue = [1,  2]' in wrapped
    cfg.originals["data"] = plan.server.original_entry_bytes
    cfg.unwrap("data")
    assert cfg.dump() == original


def test_url_is_report_only(tmp_path):
    path = tmp_path / "config.toml"
    path.write_text('[mcp_servers.remote]\nurl = "https://e.test/mcp"\nstartup_timeout_sec = 10\n', encoding="utf-8")
    cfg = CodexConfig(path, tmp_path)
    cfg.load()
    server = cfg.servers()[0]
    assert server.kind == "url" and not server.writable and plan_for(server) is None


def test_multiline_args_are_unwrappable_not_reformatted(tmp_path):
    path = tmp_path / "config.toml"
    raw = '[mcp_servers.data]\ncommand = "node"\nargs = [\n  "s.js",\n]\n'
    path.write_text(raw, encoding="utf-8")
    cfg = CodexConfig(path, tmp_path)
    with pytest.raises(ConfigError) as caught:
        cfg.load()
    assert caught.value.reason == "unwrappable here" and path.read_text(encoding="utf-8") == raw
