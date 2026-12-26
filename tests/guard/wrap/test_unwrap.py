import os
from omit_guard.wrap.backup import backup_root, ensure_backup, load_index, put_record, run_lock
from omit_guard.wrap.discover import config_for_path
from omit_guard.wrap.plan import plan_for
from omit_guard.wrap.types import BackupRecord
from omit_guard.wrap.unwrap import restore_records
from omit_guard.wrap.write import write_guarded

INTERPRETER = "C:/Python311/python.exe" if os.name == "nt" else "/usr/bin/python3"


def wrap_and_record(path, original, tmp_path):
    path.write_bytes(original)
    from omit_guard import install

    interpreter = install.persistent_interpreter
    install.persistent_interpreter = lambda: INTERPRETER
    try:
        cfg = config_for_path("claude-code", path)
        data = cfg.load()
        server = cfg.servers()[0]
        plan = plan_for(server)
        backup = ensure_backup("claude-code", path, data)
        cfg.wrap(server.name, plan)
        record = BackupRecord(
            host="claude-code",
            path=str(path),
            server=server.name,
            original_entry_bytes=server.original_entry_bytes,
            wrapped_entry_sha256=cfg.entry_sha256(server.name),
            file_sha256_before=cfg.file_sha256_before,
            backup_file=str(backup),
        )
        write_guarded(cfg, cfg.dump())
    finally:
        install.persistent_interpreter = interpreter
    with run_lock(["claude-code"]):
        put_record(record)
    return record



def test_unwrap_all_restores_original_bytes_and_marks_consumed(tmp_path, monkeypatch):
    path = tmp_path / ".mcp.json"
    original = b'{\r\n  "mcpServers": {"data": {"command": "node", "args": []}},\r\n  "other": [1,  2]\r\n}'
    record = wrap_and_record(path, original, tmp_path)
    unrelated_before = b'"other": [1,  2]'
    assert unrelated_before in path.read_bytes()
    with run_lock(["claude-code"]):
        assert restore_records([record]) == 0
    assert path.read_bytes() == original
    assert load_index("claude-code").records[0].consumed is True
    assert len(list(backup_root("claude-code").rglob("*.orig"))) == 2


def test_unwrap_preserves_unrelated_edit_outside_entry(tmp_path):
    path = tmp_path / ".mcp.json"
    original = b'{"mcpServers":{"data":{"command":"node","args":[]}},"other":1}'
    record = wrap_and_record(path, original, tmp_path)
    path.write_bytes(path.read_bytes().replace(b'"other":1', b'"other":2'))
    with run_lock(["claude-code"]):
        assert restore_records([record]) == 0
    assert b'"other":2' in path.read_bytes() and b'"command":"node"' in path.read_bytes()


def test_changed_wrapped_entry_refuses_whole_file(tmp_path, capsys):
    path = tmp_path / ".mcp.json"
    record = wrap_and_record(path, b'{"mcpServers":{"data":{"command":"node","args":[]}}}', tmp_path)
    path.write_text('{"mcpServers":{"data":{"command":"changed","args":[]}}}', encoding="utf-8")
    before = path.read_bytes()
    with run_lock(["claude-code"]):
        assert restore_records([record]) == 1
    assert path.read_bytes() == before
    assert "wrapped entry changed, unwrap refused" in capsys.readouterr().err
    assert load_index("claude-code").records[0].consumed is False


def test_restored_file_is_consumed_even_when_another_refuses(tmp_path):
    original = b'{"mcpServers":{"data":{"command":"node","args":[]}}}'
    for name in ("good", "bad"):
        (tmp_path / name).mkdir()
    good = wrap_and_record(tmp_path / "good" / ".mcp.json", original, tmp_path)
    bad = wrap_and_record(tmp_path / "bad" / ".mcp.json", original, tmp_path)
    (tmp_path / "bad" / ".mcp.json").write_text('{"mcpServers":{"data":{"command":"x","args":[]}}}', encoding="utf-8")
    with run_lock(["claude-code"]):
        assert restore_records([good, bad]) == 1
    consumed = {record.path: record.consumed for record in load_index("claude-code").records}
    assert consumed == {good.path: True, bad.path: False}
