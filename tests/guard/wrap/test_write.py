import os

import pytest

from omit_guard.wrap.errors import ConfigError
from omit_guard.wrap.json_config import JsonConfig
from omit_guard.wrap.write import CONFIG_CHANGED_TEXT, ConfigChanged, atomic_replace, write_guarded


def test_concurrent_change_is_refused_without_overwriting_user_edit(tmp_path):
    path = tmp_path / ".mcp.json"
    path.write_text('{"mcpServers":{"data":{"command":"node","args":[]}}}', encoding="utf-8")
    cfg = JsonConfig("claude-code", path, "project", tmp_path, stdio_write=True)
    cfg.load()
    path.write_text('{"mcpServers":{"data":{"command":"user-edit","args":[]}}}', encoding="utf-8")
    with pytest.raises(ConfigChanged) as caught:
        write_guarded(cfg, cfg.dump())
    assert str(caught.value) == CONFIG_CHANGED_TEXT
    assert path.read_text(encoding="utf-8") == '{"mcpServers":{"data":{"command":"user-edit","args":[]}}}'
    assert list(tmp_path.glob(".omit-guard-*.tmp")) == []


def test_windows_permission_error_leaves_original_and_no_temp(tmp_path, monkeypatch):
    path = tmp_path / ".mcp.json"
    original = b'{"mcpServers":{"data":{"command":"node","args":[]}}}'
    path.write_bytes(original)
    cfg = JsonConfig("claude-code", path, "project", tmp_path, stdio_write=True)
    cfg.load()

    def denied(*args):
        raise PermissionError

    monkeypatch.setattr(os, "replace", denied)
    with pytest.raises(ConfigChanged):
        write_guarded(cfg, cfg.dump())
    assert path.read_bytes() == original and list(tmp_path.glob(".omit-guard-*.tmp")) == []


def test_symlink_outside_expected_root_is_refused(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    outside = tmp_path / "outside.json"
    outside.write_text('{"mcpServers":{}}', encoding="utf-8")
    link = root / ".mcp.json"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symlink unavailable")
    cfg = JsonConfig("claude-code", link, "project", root, stdio_write=True)
    with pytest.raises(ConfigError):
        cfg.load()


def test_atomic_replace_writes_bytes(tmp_path):
    path = tmp_path / ".mcp.json"
    path.write_bytes(b"one")
    atomic_replace(path, b"two")
    assert path.read_bytes() == b"two"
    assert list(tmp_path.glob(".omit-guard-*.tmp")) == []
