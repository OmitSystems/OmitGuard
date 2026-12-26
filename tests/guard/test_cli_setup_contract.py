import inspect

import pytest

from omit_guard.setup_flow import run_setup


@pytest.fixture
def run(capsys):
    from omit_guard.cli import main

    def _run(*argv, tty=True, **kw):
        code = main(list(argv), stdin_isatty=lambda: tty, prompt=kw.get("prompt", lambda p: "n"),
                    getpass_fn=lambda p: "pw")
        return code, capsys.readouterr()

    return _run


def test_run_setup_signature_is_frozen():
    parameters = inspect.signature(run_setup).parameters
    assert list(parameters) == ["prompt", "is_console", "hosts"]
    assert parameters["hosts"].default is inspect.Parameter.empty


def test_install_subparser_calls_frozen_entry_point(monkeypatch, run):
    import omit_guard.install as install
    seen = {}

    def fake(host, scope, prompt, is_console):
        seen.update(host=host, scope=scope, prompt=prompt, is_console=is_console)
        return 7

    monkeypatch.setattr(install, "run_install", fake)
    code, _ = run("install", "claude-code", "--scope", "project")
    assert code == 7
    assert seen["host"] == "claude-code" and seen["scope"] == "project"
    assert seen["is_console"] is True and callable(seen["prompt"])


def test_install_scope_defaults_to_user(monkeypatch, run):
    import omit_guard.install as install
    seen = {}
    monkeypatch.setattr(install, "run_install", lambda host, scope, prompt, is_console: seen.update(scope=scope) or 0)
    assert run("install", "hermes")[0] == 0 and seen["scope"] == "user"
