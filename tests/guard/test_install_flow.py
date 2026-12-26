import json
import os
import subprocess
import sys
import time
import tomllib
from pathlib import Path

import pytest

_SRC = str(Path(__file__).resolve().parents[2] / "packages" / "omit-guard" / "src")
for _name in [n for n in sys.modules if n == "omit_guard" or n.startswith("omit_guard.")]:
    del sys.modules[_name]
if sys.path[0] != _SRC:
    sys.path.insert(0, _SRC)

import omit_guard.install as install
import omit_guard.names as names
from omit_guard.install import (
    CLAUDE_MANUAL_STEPS,
    CLAUDE_PLUGIN,
    HERMES_MANUAL_STEPS,
    HERMES_PLUGIN,
    InstallPaths,
    run_install,
)

ROOT = Path(__file__).resolve().parents[2]

calls: list = []
setup_calls: list = []
shell_flags: list = []

_RECORDER = r'''
import json
import sys
from pathlib import Path

here = Path(__file__).parent
state = json.loads((here / "state.json").read_text(encoding="utf-8"))
record = here / "calls.json"
data = json.loads(record.read_text(encoding="utf-8")) if record.exists() else []
tool, args = sys.argv[1], sys.argv[2:]
data.append([tool, *args])
record.write_text(json.dumps(data), encoding="utf-8")
installed = bool(state.get(tool, {}).get("installed"))
if tool == "claude":
    if args[:3] == ["plugin", "marketplace", "add"]:
        if installed:
            print("marketplace already exists")
            sys.exit(1)
        sys.exit(0)
    if args[:2] == ["plugin", "install"]:
        if installed:
            print("plugin already installed")
            sys.exit(1)
        sys.exit(0)
    if args[:2] == ["plugin", "list"]:
        if installed:
            print("omit-guard@omit 0.1.0 enabled")
        sys.exit(0)
elif tool == "hermes":
    if args[:2] == ["plugins", "install"]:
        if installed:
            print("plugin already installed")
            sys.exit(1)
        sys.exit(0)
    if args[:2] == ["plugins", "list"]:
        if installed:
            print("omit-guard enabled")
        sys.exit(0)
sys.exit(0)
'''


def _fake_tool(directory, name, command):
    if os.name == "nt":
        (directory / f"{name}.cmd").write_text(f"@echo off\r\n{command} %*\r\n", encoding="utf-8")
    else:
        (directory / name).write_text(f'#!/bin/sh\nexec {command} "$@"\n', encoding="utf-8")
        (directory / name).chmod(0o755)


def fake_host_tools(tmp_path, monkeypatch, installed=False):
    global calls, setup_calls, shell_flags
    bin_dir = tmp_path / "bin"
    tools_dir = tmp_path / "tools"
    bin_dir.mkdir(exist_ok=True)
    tools_dir.mkdir(exist_ok=True)
    state = {
        "claude": {"installed": installed},
        "hermes": {"installed": installed},
        "uv": {},
    }
    (bin_dir / "state.json").write_text(json.dumps(state), encoding="utf-8")
    recorder = bin_dir / "rec.py"
    recorder.write_text(_RECORDER, encoding="utf-8")
    for tool in ("claude", "hermes", "uv"):
        _fake_tool(bin_dir, tool, f'"{sys.executable}" "{recorder}" {tool}')
    python = tools_dir / ("python.exe" if os.name == "nt" else "python")
    python.write_bytes(b"")
    if os.name == "nt":
        (tools_dir / "omit-guard.cmd").write_text("@echo off\r\n", encoding="utf-8")
    else:
        (tools_dir / "omit-guard").write_text(f"#!{python}\n", encoding="utf-8")
        (tools_dir / "omit-guard").chmod(0o755)
    monkeypatch.setenv(
        "PATH", os.pathsep.join([str(tools_dir), str(bin_dir), os.environ.get("PATH", "")])
    )
    (tmp_path / "elsewhere").mkdir(exist_ok=True)
    monkeypatch.setattr(install.tempfile, "gettempdir", lambda: str(tmp_path / "elsewhere"))
    monkeypatch.setattr(names, "names_state", lambda: "on")

    def fake_setup(prompt, is_console, hosts):
        setup_calls.append(list(hosts))
        return 0

    monkeypatch.setattr(install, "run_setup", fake_setup)

    real_run = subprocess.run

    def recording_run(argv, **kwargs):
        if "shell" in kwargs:
            shell_flags.append(kwargs["shell"])
        calls.append([Path(argv[0]).stem, *argv[1:]])
        return real_run(argv, **kwargs)

    monkeypatch.setattr(install.subprocess, "run", recording_run)
    calls.clear()
    setup_calls.clear()
    shell_flags.clear()
    return calls


def test_claude_install_has_exact_argv_scope_and_setup_order(tmp_path, monkeypatch):
    calls = fake_host_tools(tmp_path, monkeypatch, installed=False)
    assert run_install("claude-code", "project", lambda prompt: "y", True) == 0
    claude_calls = [call for call in calls if call[0] == "claude"]
    assert claude_calls[:2] == [
        ["claude", "plugin", "marketplace", "add", "OmitSystems/OmitGuard"],
        ["claude", "plugin", "install", "omit-guard@omit", "--scope", "project"],
    ]
    assert setup_calls == [["claude-code"]]
    assert all(flag is False for flag in shell_flags)


def test_second_claude_install_uses_plugin_list_not_error_prose(tmp_path, monkeypatch):
    calls = fake_host_tools(tmp_path, monkeypatch, installed=True)
    assert run_install("claude-code", "user", lambda prompt: "y", True) == 0
    assert ["claude", "plugin", "list"] in calls
    assert all("Successfully" not in arg for call in calls for arg in call)


def test_no_terminal_prints_manual_steps_and_edits_nothing(tmp_path, monkeypatch, capsys):
    called = []
    monkeypatch.setattr(install, "ensure_persistent_install", lambda: called.append(1))
    assert run_install("claude-code", "user", lambda prompt: "y", False) == 2
    assert called == [] and "claude plugin marketplace add" in capsys.readouterr().out


def test_missing_host_and_old_python_exit_two(tmp_path, monkeypatch):
    monkeypatch.setattr(install.sys, "version_info", (3, 10))
    assert run_install("claude-code", "user", lambda prompt: "y", True) == 2


@pytest.mark.parametrize("marker", ["OMIT_GUARD_AGENT", "CLAUDECODE"])
def test_install_refuses_agent_markers_before_preflight(marker, tmp_path, monkeypatch):
    called = []
    monkeypatch.setenv(marker, "1")
    monkeypatch.setattr(install, "ensure_persistent_install", lambda: called.append(1))
    assert run_install("claude-code", "user", lambda prompt: "y", True) == 2 and called == []


def test_manual_steps_match_install_pages():
    for host, manual in (("claude-code", CLAUDE_MANUAL_STEPS), ("hermes", HERMES_MANUAL_STEPS)):
        page = (ROOT / "docs" / "guard" / f"install-{host}.md").read_text(encoding="utf-8")
        assert all(line in page for line in manual)


def test_hermes_install_does_not_wrap(tmp_path, monkeypatch):
    calls = fake_host_tools(tmp_path, monkeypatch, installed=False)
    assert run_install("hermes", "user", lambda prompt: "y", True) == 0
    assert ["hermes", "plugins", "install", HERMES_PLUGIN, "--yes-deps", "--enable"] in calls
    assert setup_calls == [["hermes"]]
    assert all("wrap" not in arg for call in calls for arg in call)
    assert all(call[0] != "uv" for call in calls)


def test_hermes_manifest_installs_matching_package_into_hermes_env():
    package = tomllib.loads(
        (ROOT / "packages" / "omit-guard" / "pyproject.toml").read_text(encoding="utf-8")
    )
    expected = f'python_dependencies: ["omit-guard=={package["project"]["version"]}"]'
    assert expected in (
        ROOT / "packages" / "omit-guard" / "adapters" / "hermes" / "plugin.yaml"
    ).read_text(encoding="utf-8")


def test_run_decodes_child_output_as_utf8():
    child = "import sys; sys.stdout.buffer.write(bytes.fromhex('e29c93e2809d'))"
    proc = install._run([sys.executable, "-c", child])
    assert proc.stdout == "\u2713\u201d"


def test_run_turns_a_timeout_into_a_failure_and_waits_longer_for_uv_install(monkeypatch):
    limits = []

    def expired(argv, **kwargs):
        limits.append(kwargs["timeout"])
        raise subprocess.TimeoutExpired(argv, kwargs["timeout"])

    monkeypatch.setattr(install.subprocess, "run", expired)
    assert install._run(["claude", "plugin", "list"]).returncode != 0
    assert install._run(["uv", "tool", "install", "omit-guard==1"]).returncode != 0
    assert limits[0] == 60 and limits[1] >= 600


def _fake_uvx(tmp_path, monkeypatch, on_user_path):
    cache, tools, user_bin = tmp_path / "uv-cache", tmp_path / "tools", tmp_path / "user-bin"
    ephemeral = cache / "env" / "bin"
    for directory in (ephemeral, tools, user_bin):
        directory.mkdir(parents=True)
    _fake_tool(ephemeral, "omit-guard", "exit 0" if os.name != "nt" else "rem")
    if on_user_path:
        _fake_tool(user_bin, "omit-guard", "exit 0" if os.name != "nt" else "rem")
    python = tools / "python"
    python.write_bytes(b"")
    (tools / ("omit-guard.exe" if os.name == "nt" else "omit-guard")).write_bytes(b"")
    monkeypatch.setenv("PATH", os.pathsep.join([str(ephemeral), str(user_bin)]))
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    monkeypatch.setattr(install.tempfile, "gettempdir", lambda: str(tmp_path / "elsewhere"))
    monkeypatch.setattr(install, "_uv_cache_dir", lambda: str(cache))
    monkeypatch.setattr(install, "_pipx_home", lambda: "")
    monkeypatch.setattr(install, "_tool_python", lambda: str(python))
    monkeypatch.setattr(install, "package_version", lambda: "1.2.3")
    monkeypatch.setattr(install, "_run", lambda argv: subprocess.CompletedProcess(argv, 0, "", ""))
    monkeypatch.setattr(install.shutil, "which", lambda name: "uv")


def test_install_stops_before_the_plugin_when_omit_guard_is_not_on_the_user_path(tmp_path, monkeypatch, capsys):
    _fake_uvx(tmp_path, monkeypatch, on_user_path=False)
    plugin = []
    monkeypatch.setattr(install, "install_claude", lambda *args: plugin.append(1) or 0)
    assert run_install("claude-code", "user", lambda prompt: "y", True) == 2
    out = capsys.readouterr().out
    assert plugin == [] and "uv tool update-shell" in out and "new terminal" in out


def test_install_continues_when_omit_guard_is_on_the_user_path(tmp_path, monkeypatch):
    _fake_uvx(tmp_path, monkeypatch, on_user_path=True)
    assert install.ensure_persistent_install().python.endswith("python")


def test_install_prints_the_preflight_reason(monkeypatch, capsys):
    def refuse():
        raise install.PreflightError("pipx install omit-guard==1.2.3")

    monkeypatch.setattr(install, "ensure_persistent_install", refuse)
    assert run_install("claude-code", "user", lambda prompt: "y", True) == 2
    assert "pipx install omit-guard==1.2.3" in capsys.readouterr().out


def test_run_returns_when_a_grandchild_outlives_the_time_limit(monkeypatch):
    monkeypatch.setattr(install, "_LIMIT_S", 2)
    child = "import subprocess, sys; subprocess.run([sys.executable, '-c', 'import time; time.sleep(30)'])"
    start = time.monotonic()
    proc = install._run([sys.executable, "-c", child])
    assert proc.returncode == 124 and time.monotonic() - start < 20
