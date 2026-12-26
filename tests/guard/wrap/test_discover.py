import pytest

import omit_guard.wrap.discover as discover
from omit_guard.wrap import BackupIndex, DeclinedRecord, Found, Server
from omit_guard.wrap.discover import classify
from omit_guard.wrap.errors import ConfigError


def make_server(tmp_path, command=None, args=None, kind="stdio", entry=None, name="data"):
    if entry is None:
        entry = {"command": command, "args": list(args or [])}
    return Server("antigravity", tmp_path / "mcp_config.json", name, kind, "global", entry, True, "original")


def make_found(path, state, name="data", kind="stdio", server=None):
    return Found(server, "antigravity", path, "global", name, kind, state)


class FakeConfig:
    def __init__(self, path, servers=None, error=None):
        self.host = "antigravity"
        self.path = path
        self.expected_root = path.parent
        self.scope = "global"
        self._servers = servers if servers is not None else []
        self._error = error

    def load(self):
        if self._error is not None:
            raise self._error

    def servers(self):
        return self._servers


@pytest.mark.parametrize("command,args", [
    ("omit-guard", ["proxy", "--", "node"]),
    ("C:/Tools/omit-guard.exe", ["proxy", "--", "node"]),
    ("python", ["-m", "omit_guard.proxy", "--host", "x", "--", "node"]),
    ("python3", ["-m", "omit_guard.cli", "proxy", "--", "node"]),
    ("python", ["-P", "-m", "omit_guard.proxy", "--host", "x", "--", "node"]),
])
def test_wrapped_forms_are_idempotent(command, args, tmp_path):
    server = make_server(tmp_path, command=command, args=args)
    assert classify(server, set()) == ("wrapped", "already wrapped")


def test_own_and_declined_states(tmp_path):
    own = make_server(tmp_path, command="omit-guard", args=["serve"])
    plain = make_server(tmp_path, command="node", args=[])
    declined = {(plain.host, str(plain.path), plain.name)}
    assert classify(own, set())[0] == "own"
    assert classify(plain, declined) == ("declined", "declined")


def test_discover_returns_each_same_name_copy_and_unreadable_file(tmp_path, monkeypatch):
    first = make_found(tmp_path / "one.json", state="unwrapped")
    second = make_found(tmp_path / "two.json", state="wrapped")
    unreadable = make_found(tmp_path / "bad.json", state="unreadable", name="", kind="unknown", server=None)
    monkeypatch.setattr(discover, "_discover_configs", lambda home, cwd: [first, second, unreadable])
    got = discover.discover(tmp_path, tmp_path)
    assert [(f.path.name, f.state) for f in got] == [("one.json", "unwrapped"), ("two.json", "wrapped"), ("bad.json", "unreadable")]


def test_oauth_and_literal_secret_are_unwrapped_with_reason(tmp_path):
    oauth = make_server(tmp_path, kind="url", entry={"url": "https://e.test", "oauth": {}})
    literal = make_server(tmp_path, kind="url", entry={"url": "https://e.test", "headers": {"X": "literal-value"}})
    assert classify(oauth, set())[0] == "unwrapped"
    assert classify(literal, set())[1] == "move header X to an env var"
    assert "literal-value" not in classify(literal, set())[1]


def test_unwritable_serves_report_only_reasons(tmp_path):
    url_only = Server("claude-code", tmp_path / ".mcp.json", "data", "url", "project", {"url": "https://e.test"}, False, "original")
    hand = Server("claude-code", tmp_path / ".mcp.json", "data", "stdio", "user", {"command": "node", "args": []}, False, "original")
    bypass = Server("copilot-cli", tmp_path / "mcp.json", "data", "stdio", "plugin", {"command": "node", "args": []}, False, "original")
    assert classify(url_only, set()) == ("unwrapped", "url server, report only")
    assert classify(hand, set()) == ("unwrapped", "wrap by hand")
    assert classify(bypass, set()) == ("unwrapped", "possible bypass")


def test_discover_fanout_classifies_and_reports_bad_files(tmp_path, monkeypatch):
    good = FakeConfig(tmp_path / "a.json")
    wrapped = make_server(tmp_path, command="omit-guard", args=["proxy", "--", "node"])
    plain = Server("antigravity", good.path, "other", "stdio", "global", {"command": "node", "args": []}, True, "original")
    good._servers = [wrapped, plain]
    unparsable = FakeConfig(tmp_path / "b.json", error=ConfigError("unwrappable here"))
    unreadable = FakeConfig(tmp_path / "c.json", error=OSError("disk"))
    monkeypatch.setattr(discover, "CONFIG_FACTORIES", (lambda home, cwd: [good, unparsable, unreadable],))
    monkeypatch.setattr(
        discover,
        "load_index",
        lambda host: BackupIndex(declined=[DeclinedRecord("antigravity", str(good.path), "other")]),
    )
    got = discover.discover(tmp_path, tmp_path)
    assert [(f.name, f.state, f.reason) for f in got] == [
        ("data", "wrapped", "already wrapped"),
        ("other", "declined", "declined"),
        ("", "unwrapped", "unwrappable here"),
        ("", "unreadable", "unreadable"),
    ]


def test_config_for_path_builds_one_restore_config(tmp_path):
    path = tmp_path / ".mcp.json"
    originals = {"data": '{"command":"node"}'}
    cfg = discover.config_for_path("claude-code", path, originals)
    assert cfg.host == "claude-code" and cfg.expected_root == tmp_path and cfg.originals is originals
    assert cfg.path == path
    with pytest.raises(ConfigError):
        discover.config_for_path("../bad", path)


def test_discover_lists_a_shared_project_file_once(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    cwd = tmp_path / "proj"
    cwd.mkdir()
    (cwd / ".mcp.json").write_text('{"mcpServers": {"data": {"command": "node", "args": ["s.js"]}}}', encoding="utf-8")
    found = discover.discover(home, cwd)
    keys = [(f.path.resolve(), f.name) for f in found]
    assert len(keys) == len(set(keys)) and any(f.name == "data" for f in found)
