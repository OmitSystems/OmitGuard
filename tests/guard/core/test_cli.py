import os
import pathlib
import socket
import subprocess
import sys
import urllib.request

import pytest

SRC = pathlib.Path(__file__).resolve().parents[3] / "packages" / "omit-guard" / "src" / "omit_guard"


@pytest.fixture
def run(capsys):
    from omit_guard.cli import main

    def _run(*argv, tty=True, **kw):
        code = main(list(argv), stdin_isatty=lambda: tty, prompt=kw.get("prompt", lambda p: "n"),
                    getpass_fn=lambda p: "pw")
        return code, capsys.readouterr()

    return _run


def seed(text):
    from omit_guard import api

    api.redact_text(text, session_key=api.resolve_session_key(os.getcwd(), None))


def test_trace_refuses_without_tty(run):
    code, out = run("trace", "PERSON_1", tty=False)
    assert code == 1 and "human terminal" in out.err + out.out


@pytest.mark.parametrize("marker", ["OMIT_GUARD_AGENT", "CLAUDECODE"])
def test_trace_refuses_with_agent_marker(monkeypatch, run, marker):
    monkeypatch.setenv(marker, "1")
    assert run("trace", "--session")[0] == 1
    assert run("trace", "--all")[0] == 1


def test_trace_prints_value_and_labels_hygiene(run, fake_names):
    seed("John Smith met a@b.co")
    code, out = run("trace", "PERSON_1")
    assert code == 0 and "John Smith" in out.out and "hygiene only" in out.out


def test_trace_session_lists_all(run):
    seed("a@b.co")
    assert "EMAIL_ADDRESS_1" in run("trace", "--session")[1].out


def test_trace_unknown_token_exits_1(run):
    assert run("trace", "PERSON_9")[0] == 1


def test_trace_needs_token_or_session(run):
    assert run("trace")[0] == 2


def test_policy_add_and_remove_roundtrip(run):
    assert run("policy", "add", "ORG")[0] == 0 and run("policy", "remove", "ORG")[0] == 0


def test_policy_remove_secret_refused(run):
    code, out = run("policy", "remove", "SECRET")
    assert code == 2 and "always on" in out.err


def test_policy_remove_secret_refused_at_api():
    import pytest
    from omit_guard import api
    from omit_guard.errors import GuardError

    with pytest.raises(GuardError):
        api.policy_remove(session_key="k" * 16, types=frozenset({"SECRET"}))


def test_policy_unknown_type_usage_error(run):
    assert run("policy", "add", "NOPE")[0] == 2


def test_status_prints_state_and_postal_limit(run):
    out = run("status")[1].out
    assert "names" in out and "Postal addresses are not detected" in out


def test_status_names_missing_by_default(run, names_missing):
    assert "missing" in run("status")[1].out


def test_names_disable_then_status_off(run, names_missing):
    run("names", "disable")
    assert "names: off" in run("status")[1].out


def test_setup_states_limits_before_consent_prompt(run, names_missing, monkeypatch):
    monkeypatch.setattr("omit_guard.setup_flow.discover", lambda home, cwd: [])
    order = []

    def prompt(p):
        order.append(p)
        return "n"

    code, out = run("setup", prompt=prompt)
    assert "Postal addresses are not detected" in out.out and "github.com" in order[0] and "MB" in order[0]


def test_setup_declined_leaves_names_missing(run, names_missing, monkeypatch):
    monkeypatch.setattr("omit_guard.setup_flow.discover", lambda home, cwd: [])
    run("setup")
    assert "missing" in run("status")[1].out


def test_names_install_from_wheel_pins_hash(run, tmp_path):
    bad = tmp_path / "x.whl"
    bad.write_bytes(b"not it")
    assert run("names", "install", "--from", str(bad))[0] == 1


def test_sessions_purge_reports_count(run):
    seed("a@b.co")
    code, out = run("sessions", "purge")
    assert code == 0 and out.out.strip() == "0"


def test_session_new_resets_numbering(run):
    seed("a@b.co")
    run("session", "new")
    seed("c@d.co")
    out = run("trace", "--session")[1].out
    assert "EMAIL_ADDRESS_1" in out and "a@b.co" not in out


def test_serve_and_proxy_accept_host_name(monkeypatch, run):
    import sys
    import types

    seen = {}
    for mod in ("mcp_server", "proxy"):
        stub = types.ModuleType(f"omit_guard.{mod}")
        stub.main = lambda argv=None, mod=mod: seen.update({mod: (os.environ.get("OMIT_GUARD_HOST"), argv)}) or 0
        monkeypatch.setitem(sys.modules, f"omit_guard.{mod}", stub)
    monkeypatch.setenv("OMIT_GUARD_HOST", "x")
    assert run("serve", "--host", "claude-desktop")[0] == 0 and seen["mcp_server"] == ("claude-desktop", [])
    assert run("proxy", "--host", "codex", "--", "node", "srv.js", "--host", "z")[0] == 0
    assert seen["proxy"] == ("codex", ["--host", "codex", "--", "node", "srv.js", "--host", "z"])
    assert run("proxy", "--host", "codex")[0] == 2


def test_host_does_not_change_session_key(monkeypatch, run):
    from omit_guard import api

    before = api.resolve_session_key(os.getcwd(), None)
    monkeypatch.setenv("OMIT_GUARD_HOST", "codex")
    assert api.resolve_session_key(os.getcwd(), None) == before


def test_missing_server_module_exits_2(monkeypatch, run):
    import sys

    monkeypatch.setitem(sys.modules, "omit_guard.mcp_server", None)
    code, out = run("serve")
    assert code == 2 and "not installed" in out.err


def test_status_prints_gate_row(monkeypatch, run):
    monkeypatch.setenv("OMIT_GUARD_HOST", "codex")
    assert "Unverified" in run("status")[1].out


def test_no_command_invokes_pip():
    src = "".join(f.read_text() for f in SRC.glob("*.py"))
    assert not any(w in src for w in ('"pip"', "'pip'", "ensurepip"))


def test_init_passphrase_mismatch():
    from omit_guard.cli import main

    assert main(["init", "--passphrase"], getpass_fn=iter(["a", "b"]).__next__) == 1


def test_init_passphrase_then_trace_prompts_and_labels_no_hygiene(capsys):
    from omit_guard.cli import main

    seed("a@b.co")
    assert main(["init", "--passphrase"], stdin_isatty=lambda: True, getpass_fn=lambda p: "pw") == 0
    assert main(["trace", "--session"], stdin_isatty=lambda: True, getpass_fn=lambda p: "pw") == 0
    out = capsys.readouterr().out
    assert "hygiene only" not in out


def test_error_output_never_contains_values(run):
    seed("secret.person@ex.com")
    out = run("trace", "NOPE_1")[1]
    assert "secret.person" not in out.out + out.err and "NOPE" not in out.out + out.err


def test_usage_error_does_not_echo_argument(run):
    out = run("bogus-secret-arg")[1]
    assert "bogus-secret-arg" not in out.out + out.err


def test_model_cannot_reach_policy_remove_or_trace_by_import():
    for f in SRC.glob("*.py"):
        if f.name in {"mcp_server.py", "proxy.py"}:
            text = f.read_text()
            assert "policy_remove" not in text and "api.trace" not in text


def _sub(*argv, stdin=subprocess.DEVNULL):
    env = dict(os.environ, PYTHONPATH=str(SRC.parent))
    return subprocess.run([sys.executable, "-m", "omit_guard.cli", *argv], stdin=stdin,
                          capture_output=True, text=True, env=env)


def test_is_console_requires_stdin_and_stdout(monkeypatch):
    from omit_guard import cli

    monkeypatch.setattr(cli, "_console_fd", lambda fd: fd == 0)
    assert cli._is_console() is False
    monkeypatch.setattr(cli, "_console_fd", lambda fd: True)
    assert cli._is_console() is True


def test_default_gate_resolved_lazily_and_refuses(monkeypatch, capsys):
    from omit_guard import cli

    monkeypatch.setattr(cli, "_is_console", lambda: False)
    assert cli.main(["trace", "--session"]) == 1
    assert "human terminal" in capsys.readouterr().err


@pytest.mark.skipif(os.name != "nt", reason="NUL console behaviour is Windows specific")
def test_trace_refused_with_nul_stdin_subprocess():
    seed("secret.person@ex.com")
    env_dir = os.environ["OMIT_DATA_DIR"]
    assert env_dir
    r = _sub("trace", "--session")
    assert r.returncode == 1 and "secret.person" not in r.stdout + r.stderr


GATED = [
    ("trace", "--session"), ("policy", "remove", "ORG"), ("names", "disable"), ("names", "install"),
    ("setup",), ("session", "new"), ("sessions", "purge"), ("init", "--passphrase"),
    ("unwrap", "--all"),
]


@pytest.mark.parametrize("argv", GATED)
def test_mutating_commands_refused_without_console(argv, run):
    code, out = run(*argv, tty=False)
    assert code == 1 and "human terminal" in out.err


@pytest.mark.parametrize("argv", GATED)
@pytest.mark.parametrize("marker", ["OMIT_GUARD_AGENT", "CLAUDECODE"])
def test_mutating_commands_refused_with_agent_marker(argv, marker, monkeypatch, run):
    monkeypatch.setenv(marker, "1")
    code, out = run(*argv)
    assert code == 1 and "human terminal" in out.err


def test_refused_setup_does_not_touch_names(names_missing, monkeypatch, capsys):
    from omit_guard import cli

    called = []
    monkeypatch.setattr(cli.names, "install", lambda **kw: called.append(1))
    cli.main(["setup"], stdin_isatty=lambda: False)
    assert not called


def test_status_and_bare_sessions_stay_open(run):
    assert run("status", tty=False)[0] == 0 and run("sessions", tty=False)[0] == 0


def test_help_text_is_honest(capsys):
    from omit_guard.cli import main

    flat = lambda: " ".join(capsys.readouterr().out.split())  # noqa: E731
    main(["--help"])
    top = flat()
    assert "Human-only" not in top and "intended for a human terminal" in top
    main(["trace", "--help"])
    assert "hygiene check only, not a security boundary; an agent with a shell can run this" in flat()


def test_status_and_setup_print_hygiene_line(run, names_missing, monkeypatch):
    monkeypatch.setattr("omit_guard.setup_flow.discover", lambda home, cwd: [])
    assert "hygiene only" in run("status")[1].out
    assert "hygiene only" in run("setup")[1].out


def test_status_no_hygiene_line_when_passphrase_sealed(capsys):
    from omit_guard.cli import main

    main(["init", "--passphrase"], stdin_isatty=lambda: True, getpass_fn=lambda p: "pw")
    capsys.readouterr()
    main(["status"])
    assert "hygiene only" not in capsys.readouterr().out


def test_module_entrypoint_help():
    r = _sub("--help")
    assert r.returncode == 0 and "omit-guard" in r.stdout


def test_host_flag_leaves_session_unchanged(monkeypatch, run):
    import types

    from omit_guard import api

    for mod in ("mcp_server", "proxy"):
        stub = types.ModuleType(f"omit_guard.{mod}")
        stub.main = lambda argv=None: 0
        monkeypatch.setitem(sys.modules, f"omit_guard.{mod}", stub)
    monkeypatch.setenv("OMIT_GUARD_SESSION", "abcdef0123456789")
    before = api.resolve_session_key(os.getcwd(), None)
    run("serve", "--host", "X")
    run("proxy", "--host", "X", "--", "cmd")
    assert os.environ["OMIT_GUARD_SESSION"] == "abcdef0123456789"
    assert api.resolve_session_key(os.getcwd(), None) == before == "abcdef0123456789"
    monkeypatch.delenv("OMIT_GUARD_SESSION")
    base = api.resolve_session_key(os.getcwd(), None)
    run("serve", "--host", "Y")
    assert api.resolve_session_key(os.getcwd(), None) == base


def test_no_network_outside_setup_and_install(monkeypatch, run, tmp_path):
    def boom(*a, **k):
        raise AssertionError("network")

    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(urllib.request, "urlopen", boom)
    seed("a@b.co")
    cmds = [("status",), ("sessions",), ("sessions", "purge"), ("trace", "--session"), ("trace", "EMAIL_ADDRESS_1"),
            ("policy", "add", "ORG"), ("policy", "remove", "ORG"), ("names", "disable"), ("session", "new"),
            ("init", "--passphrase")]
    for c in cmds:
        code, out = run(*c)
        assert "network" not in out.out + out.err and code in (0, 1)


def test_unknown_type_message_does_not_echo(run):
    code, out = run("policy", "add", "LEAKY_VALUE_X")
    assert code == 2 and "LEAKY_VALUE_X" not in out.out + out.err


def test_trace_passes_passphrase_provider_through(monkeypatch, run):
    from omit_guard import api

    seen = {}
    monkeypatch.setattr(api, "trace_all", lambda **kw: seen.update(kw) or {})
    run("trace", "--session")
    assert callable(seen["passphrase_provider"])


def test_proxy_command_reaches_the_real_proxy(monkeypatch, run):
    import asyncio
    from omit_guard import proxy

    seen = {}

    async def fake_run(cmd, **kw):
        seen["cmd"] = cmd
        return 0

    monkeypatch.setattr(proxy, "run", fake_run)
    monkeypatch.setattr(proxy.os, "_exit", lambda rc: seen.update(rc=rc))
    run("proxy", "--host", "codex", "--", "node", "srv.js")
    assert seen == {"cmd": ["node", "srv.js"], "rc": 0}
