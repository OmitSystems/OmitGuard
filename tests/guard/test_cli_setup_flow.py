import hashlib
import json
import socket
import sys
import types

import pytest


class ConfigChanged(RuntimeError):
    pass


def fake_write_module(monkeypatch):
    import omit_guard.setup_flow  # noqa: F401

    mod = types.ModuleType("omit_guard.wrap.write")
    mod.CONFIG_CHANGED_TEXT = "config changed during setup, nothing written"
    mod.ConfigChanged = ConfigChanged
    monkeypatch.setitem(sys.modules, "omit_guard.wrap.write", mod)
    return ConfigChanged


class FakeConfig:
    def __init__(self, path, original, wrapped):
        from omit_guard.wrap.types import Server

        self.host = "claude-code"
        self.path = path
        self.expected_root = path.parent
        self.originals = {}
        self.file_sha256_before = hashlib.sha256(original).hexdigest()
        self.mtime_ns = 0
        self._wrapped = wrapped
        self.rollback_hashes = []
        self._server = Server(host=self.host, path=path, name="data", kind="stdio", scope="data",
                              entry={"command": "node"}, writable=True,
                              original_entry_bytes='{"command": "node"}')

    def load(self):
        return self.path.read_bytes()

    def servers(self):
        return [self._server]

    def wrap(self, name, plan):
        return None

    def unwrap(self, name):
        return None

    def dump(self):
        return self._wrapped

    def entry_sha256(self, name):
        return hashlib.sha256(self._wrapped).hexdigest()

    def write_guarded(self, cfg, new_bytes):
        self.path.write_bytes(new_bytes)

    def atomic_replace(self, path, new_bytes, expected_sha256=None):
        self.rollback_hashes.append(expected_sha256)
        if expected_sha256 is None or hashlib.sha256(path.read_bytes()).hexdigest() == expected_sha256:
            path.write_bytes(new_bytes)


def make_found(state, tmp_path):
    from omit_guard.wrap.types import Found, Server

    path = tmp_path / ".mcp.json"
    path.write_bytes(b"original")
    server = Server(host="claude-code", path=path, name="data", kind="stdio", scope="data",
                    entry={"command": "node"}, writable=True, original_entry_bytes='{"command": "node"}')
    return Found(server=server, host="claude-code", path=path, scope="data", name="data",
                 kind="stdio", state=state)


def make_plan(server):
    from omit_guard.wrap.types import WrapPlan

    return WrapPlan(server=server,
                    entry={"command": "PY", "args": ["-m", "omit_guard.proxy", "--host", server.host, "--", "node"]})


def make_record(server):
    from omit_guard.wrap.types import BackupRecord

    return BackupRecord(host="claude-code", path="C:/work/.mcp.json", server=server,
                        original_entry_bytes='{"command": "node"}', wrapped_entry_sha256="0" * 64,
                        file_sha256_before="1" * 64, backup_file="b.orig")


@pytest.fixture
def fake_boundaries(monkeypatch):
    import contextlib

    import omit_guard.setup_flow as setup_flow

    class Recorder:
        def __init__(self):
            self.events = []
            self.edits = []
            self.declined = []
            self.locks = []

    rec = Recorder()

    def lock(hosts):
        rec.events.append("lock")
        rec.locks.append(list(hosts))
        return contextlib.nullcontext()

    def names(prompt):
        rec.events.append("names")
        try:
            prompt("names consent")
        except TypeError:
            prompt()

    def edit(found, backed_up):
        rec.events.append("edit")
        rec.edits.append(found)
        return 0

    def declined(host, path, server):
        rec.events.append("decline")
        rec.declined.append((host, path, server))

    def restore(records):
        rec.events.append("restore")
        return 0

    monkeypatch.setattr(setup_flow, "run_lock", lock)
    monkeypatch.setattr(setup_flow, "offer_names", names)
    monkeypatch.setattr(setup_flow, "_edit_found", edit)
    monkeypatch.setattr(setup_flow, "put_declined", declined)
    monkeypatch.setattr(setup_flow, "put_record", lambda record: None)
    monkeypatch.setattr(setup_flow, "restore_records", restore)
    return rec


def test_empty_answer_declines_without_edit_and_updates_state(tmp_path, monkeypatch, fake_boundaries):
    import omit_guard.setup_flow as setup_flow
    from omit_guard import api
    from omit_guard.setup_flow import run_setup

    found = make_found("unwrapped", tmp_path)
    monkeypatch.setattr(setup_flow, "discover", lambda home, cwd: [found])
    monkeypatch.setattr(setup_flow, "_edit_found", lambda *args: (_ for _ in ()).throw(AssertionError("edit")))
    code = run_setup(iter(["n", ""]).__next__, True, [])
    assert code == 0 and found.path.read_bytes() == b"original"
    state = json.loads((api.data_dir() / "setup-state.json").read_text())
    assert state["unwrapped"] == 0 and state["declined"] == 1 and state["timestamp"].endswith("Z")
    assert fake_boundaries.declined == [("claude-code", found.path, "data")]
    assert fake_boundaries.events[:2] == ["lock", "names"]


def test_accept_edits_once_and_wrapped_second_discovery_is_noop(tmp_path, monkeypatch, fake_boundaries):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import run_setup

    unwrapped = make_found("unwrapped", tmp_path)
    wrapped = make_found("wrapped", tmp_path)
    monkeypatch.setattr(setup_flow, "discover", iter([[unwrapped], [wrapped]]).__next__)
    assert run_setup(iter(["n", "y"]).__next__, True, []) == 0
    assert run_setup(lambda prompt: "y", True, []) == 0
    assert fake_boundaries.edits == [unwrapped]


def test_tracked_file_warning_defaults_to_no(tmp_path, monkeypatch, fake_boundaries, capsys):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import run_setup

    found = make_found("unwrapped", tmp_path)
    monkeypatch.setattr(setup_flow, "discover", lambda home, cwd: [found])
    monkeypatch.setattr(setup_flow, "tracked_or_unknown", lambda path: True)
    code = run_setup(iter(["n", "y", ""]).__next__, True, [])
    assert found.path.read_bytes() == b"original" and code == 0 and fake_boundaries.edits == []
    out = capsys.readouterr().out
    assert "shared with teammates" in out and "machine-specific absolute path" in out and "default answer is no" in out


def test_preview_never_contains_env_header_or_url_values():
    from omit_guard.setup_flow import display_entry

    preview = display_entry({"url": "https://example.test/private-path", "env": {"TOKEN": "literal-secret"}, "headers": {"X": "literal-header"}})
    out = json.dumps(preview)
    assert "literal-secret" not in out and "literal-header" not in out and "private-path" not in out
    assert preview["env"]["TOKEN"] == "<withheld>" and preview["headers"]["X"] == "<withheld>"


def test_index_failure_rolls_back_config(tmp_path, monkeypatch):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import _edit_found

    found = make_found("unwrapped", tmp_path)
    cfg = FakeConfig(found.path, b"original", b"wrapped")
    monkeypatch.setattr(setup_flow, "config_for_path", lambda *args: cfg)
    monkeypatch.setattr(setup_flow, "plan_for", lambda server: make_plan(server))
    monkeypatch.setattr(setup_flow, "ensure_backup", lambda *args: found.path.with_suffix(".orig"))
    monkeypatch.setattr(setup_flow, "write_guarded", cfg.write_guarded)
    monkeypatch.setattr(setup_flow, "atomic_replace", cfg.atomic_replace)
    monkeypatch.setattr(setup_flow, "put_record", lambda record: (_ for _ in ()).throw(OSError()))
    assert _edit_found(found, set()) == 1
    assert found.path.read_bytes() == b"original" and cfg.rollback_hashes == [hashlib.sha256(b"wrapped").hexdigest()]


def test_permission_error_prints_fixed_text_and_leaves_no_temp(tmp_path, monkeypatch, capsys):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import _edit_found

    found = make_found("unwrapped", tmp_path)
    ConfigChanged = fake_write_module(monkeypatch)
    monkeypatch.setattr(setup_flow, "config_for_path", lambda *args: FakeConfig(found.path, b"original", b"wrapped"))
    monkeypatch.setattr(setup_flow, "plan_for", lambda server: make_plan(server))
    monkeypatch.setattr(setup_flow, "ensure_backup", lambda *args: found.path.with_suffix(".orig"))
    monkeypatch.setattr(setup_flow, "write_guarded", lambda *args: (_ for _ in ()).throw(ConfigChanged()))
    assert _edit_found(found, set()) == 1
    assert found.path.read_bytes() == b"original"
    assert capsys.readouterr().err == "config changed during setup, nothing written\n"
    assert list(tmp_path.glob(".omit-guard-*.tmp")) == []


def test_setup_never_contacts_an_mcp_server(tmp_path, monkeypatch, fake_boundaries):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import run_setup

    found = make_found("unwrapped", tmp_path)
    monkeypatch.setattr(setup_flow, "discover", lambda home, cwd: [found])

    def no_network(*args):
        raise AssertionError("network")

    monkeypatch.setattr(socket.socket, "connect", no_network)
    assert run_setup(iter(["n", "n"]).__next__, True, []) == 0


def test_hermes_setup_is_names_only_and_says_wrap_is_unsupported(monkeypatch, fake_boundaries, capsys):
    import omit_guard.setup_flow as setup_flow
    from omit_guard import api
    from omit_guard.setup_flow import run_setup

    monkeypatch.setattr(setup_flow, "discover", lambda home, cwd: (_ for _ in ()).throw(AssertionError("discovery")))
    assert run_setup(lambda prompt: "n", True, ["hermes"]) == 0
    assert "hermes: setup wrap not supported in v1" in capsys.readouterr().out
    state = json.loads((api.data_dir() / "setup-state.json").read_text())
    assert state["unwrapped"] == 0 and state["declined"] == 0 and fake_boundaries.edits == []


def test_unwrap_one_server_uses_host_and_server_filter(tmp_path, monkeypatch, fake_boundaries):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import run_unwrap

    record = make_record("data")
    seen = {}
    monkeypatch.setattr(setup_flow, "_records", lambda host, server: seen.update(host=host, server=server) or [record])
    selected = []
    monkeypatch.setattr(setup_flow, "restore_records", lambda records: selected.extend(records) or 0)
    assert run_unwrap("claude-code", "data", False, lambda prompt: "y", True, False) == 0
    assert seen == {"host": "claude-code", "server": "data"} and selected == [record]


def test_unwrap_prompts_and_restores_only_accepted_records(tmp_path, monkeypatch, fake_boundaries):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import run_unwrap

    records = [make_record("data"), make_record("other")]
    monkeypatch.setattr(setup_flow, "_records", lambda host, server: records)
    selected = []
    monkeypatch.setattr(setup_flow, "restore_records", lambda records: selected.extend(records) or 0)
    assert run_unwrap(None, None, True, iter(["y", "n"]).__next__, True, False) == 0
    assert selected == [records[0]]


def test_preview_masks_credentials_and_leaves_the_entry_alone():
    import copy

    from omit_guard.setup_flow import display_entry

    github = "ghp_" + "a1B2" * 9
    entry = {"command": "npx", "bearer_token": "v-bearer",
             "args": ["server", "--api-key", "v-flag", "--token=v-eq", "-H", "Authorization: v-header",
                      "-e", "DB_PASSWORD=v-env", "postgres://bob:v-userinfo@db/x", "https://e.test/?api_key=v-query",
                      "-c", "run --client-secret v-inline", github, "--verbose", "plain"]}
    before = copy.deepcopy(entry)
    preview = display_entry(entry)
    out = json.dumps(preview)
    assert "v-" not in out and github not in out
    assert "--verbose" in out and "plain" in out and "npx" in out and "@db/x" in out
    assert entry == before


def test_unwrap_unknown_server_says_so_and_fails(monkeypatch, fake_boundaries, capsys):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import run_unwrap

    monkeypatch.setattr(setup_flow, "_records", lambda host, server: [])
    assert run_unwrap(None, "typo", False, lambda prompt: "y", True, False) == 1
    assert "no wrapped server named typo" in capsys.readouterr().err
    assert run_unwrap(None, None, True, lambda prompt: "y", True, False) == 0


def test_missing_persistent_python_says_what_to_install(tmp_path, monkeypatch, capsys):
    import omit_guard.install
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import _edit_found

    found = make_found("unwrapped", tmp_path)
    cfg = FakeConfig(found.path, b"original", b"wrapped")
    cfg._server.entry["args"] = []
    monkeypatch.setattr(omit_guard.install, "_tool_python", lambda: "")
    monkeypatch.setattr(setup_flow, "config_for_path", lambda *args: cfg)
    assert _edit_found(found, set()) == 1
    out = capsys.readouterr().out
    assert "uv tool install omit-guard" in out and "pipx install omit-guard" in out
    assert found.path.read_bytes() == b"original"


def test_setup_offers_a_declined_server_again(tmp_path, monkeypatch, fake_boundaries):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import run_setup

    found = make_found("declined", tmp_path)
    monkeypatch.setattr(setup_flow, "discover", lambda home, cwd: [found])
    assert run_setup(iter(["n", "y"]).__next__, True, []) == 0
    assert fake_boundaries.edits == [found]


def test_declined_server_that_fails_to_wrap_is_not_a_success(tmp_path, monkeypatch, fake_boundaries):
    import omit_guard.setup_flow as setup_flow
    from omit_guard.setup_flow import run_setup

    found = make_found("declined", tmp_path)
    monkeypatch.setattr(setup_flow, "discover", lambda home, cwd: [found])
    monkeypatch.setattr(setup_flow, "_edit_found", lambda *args: 1)
    assert run_setup(iter(["n", "y"]).__next__, True, []) == 1
