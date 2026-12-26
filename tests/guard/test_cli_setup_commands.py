import json
from pathlib import Path

import pytest


@pytest.fixture
def run(capsys):
    from omit_guard.cli import main

    def _run(*argv, tty=True, **kw):
        code = main(list(argv), stdin_isatty=lambda: tty, prompt=kw.get("prompt", lambda p: "n"),
                    getpass_fn=lambda p: "pw")
        return code, capsys.readouterr()

    return _run


def test_proxy_bad_argument_is_only_fixed_stderr(run):
    code, out = run("proxy", "--host", "x", "--url", "https://e.test", "--", "node")
    assert code == 2 and out.err == "GUARD_BAD_ARGUMENT\n"
    assert "https://e.test" not in out.out + out.err and "usage" not in out.err


def test_hook_bad_argument_is_only_fixed_stderr(run):
    code, out = run("hook", "post-tool-use", "unexpected-secret")
    assert code == 2 and out.err == "GUARD_BAD_ARGUMENT\n"
    assert "unexpected-secret" not in out.out + out.err


def test_pre_hook_matches_existing_adapter(run, monkeypatch):
    root = Path(__file__).resolve().parents[2] / "packages" / "omit-guard" / "adapters" / "claude"
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(root))
    code, out = run("hook", "pre-tool-use")
    payload = json.loads(out.out)
    assert code == 0 and payload["hookSpecificOutput"]["permissionDecision"] == "deny"
    assert payload["hookSpecificOutput"]["permissionDecisionReason"] == "Use guard_fetch for this source"


def test_check_has_own_label_and_needs_no_terminal(monkeypatch, run):
    import omit_guard.setup_flow as flow
    from omit_guard import cli
    monkeypatch.setattr(flow, "run_check", lambda hosts: 0)
    monkeypatch.setattr(cli, "_human", lambda *args: (_ for _ in ()).throw(AssertionError("must not gate check")))
    assert run("setup", "--check", tty=False)[0] == 0
    args = cli._build().parse_args(["setup", "--check"])
    assert cli._gated(args) == "setup --check"


def test_check_allows_agent_marker_because_it_is_read_only(monkeypatch, run):
    import omit_guard.setup_flow as flow
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setattr(flow, "run_check", lambda hosts: 0)
    assert run("setup", "--check", tty=False)[0] == 0


def test_unwrap_refusal_does_not_call_restore(monkeypatch, run):
    import omit_guard.setup_flow as flow
    called = []
    monkeypatch.setattr(flow, "run_unwrap", lambda *args: called.append(args) or 0)
    assert run("unwrap", "--all", tty=False)[0] == 1 and called == []
