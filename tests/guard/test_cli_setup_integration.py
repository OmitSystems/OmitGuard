import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

JSON_ENTRY = {"command": "node", "args": ["server.js"]}
JSON_CONFIG = {"mcpServers": {"data": dict(JSON_ENTRY)}}
TOML_CONFIG = '[mcp_servers.data]\ncommand = "node"\nargs = ["server.js"]\n'
INTERPRETER = "C:/Python311/python.exe" if os.name == "nt" else "/usr/bin/python3"

BAD_URLS = [
    ("query", "https://example.test/mcp?token=x"),
    ("userinfo", "https://user:pass@example.test/mcp"),
    ("fragment", "https://example.test/mcp#frag"),
    ("non-loopback-http", "http://example.test/mcp"),
    ("invalid-scheme", "ftp://example.test/mcp"),
]

CONFIG_NAMES = {".mcp.json", ".claude.json", "mcp-config.json", "mcp_config.json", "config.toml"}


def _host_cases():
    return [
        ("claude-code", (".claude-project", ".mcp.json"), "json"),
        ("copilot-cli", (".copilot", "mcp-config.json"), "json"),
        ("antigravity", (".gemini", "config", "mcp_config.json"), "json"),
        ("codex", (".codex", "config.toml"), "toml"),
    ]


@pytest.fixture(params=[case[0] for case in _host_cases()], ids=[case[0] for case in _host_cases()])
def host_case(request, tmp_path, monkeypatch):
    import omit_guard.setup_flow as setup_flow

    host, parts, kind = next(case for case in _host_cases() if case[0] == request.param)
    home = tmp_path / "home"
    cwd = tmp_path / "cwd"
    home.mkdir()
    cwd.mkdir()
    path = home.joinpath(*parts)
    path.parent.mkdir(parents=True, exist_ok=True)
    original = TOML_CONFIG.encode() if kind == "toml" else json.dumps(JSON_CONFIG).encode()
    path.write_bytes(original)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    if host == "claude-code":
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(path.parent))
    monkeypatch.chdir(cwd)
    monkeypatch.setattr(setup_flow, "tracked_or_unknown", lambda target: False)
    return path, original, host


def test_setup_wrap_check_unwrap_round_trip_for_every_write_host(host_case, tmp_path, monkeypatch):
    import omit_guard.install
    from omit_guard import cli

    path, original, argv = host_case
    monkeypatch.setattr(omit_guard.install, "persistent_interpreter", lambda: INTERPRETER)
    assert cli.main(["setup"], stdin_isatty=lambda: True, prompt=iter(["n", "y"]).__next__) == 0
    wrapped = path.read_bytes()
    assert wrapped != original and json.dumps(str(sys.executable))[1:-1].encode() not in wrapped
    assert cli.main(["setup", "--check"], stdin_isatty=lambda: False) == 0
    assert cli.main(["unwrap", "--host", argv, "--all", "--yes"], stdin_isatty=lambda: True, prompt=lambda prompt: "y") == 0
    assert path.read_bytes() == original


@pytest.mark.parametrize("url", [value for _, value in BAD_URLS], ids=[name for name, _ in BAD_URLS])
def test_url_validation_agrees_between_setup_and_proxy(url):
    from omit_guard import proxy
    from omit_guard.wrap.plan import RefuseWrap, validate_url

    with pytest.raises(RefuseWrap):
        validate_url(url)
    assert proxy.main(["--host", "antigravity", "--url", url]) == 2


@pytest.fixture
def antigravity_url_config(tmp_path, monkeypatch):
    home = tmp_path / "home"
    path = home / ".gemini" / "config" / "mcp_config.json"
    path.parent.mkdir(parents=True)
    wrapped = {"mcpServers": {"remote": {
        "command": INTERPRETER,
        "args": ["-m", "omit_guard.proxy", "--host", "antigravity", "--url", "https://example.test/mcp"],
    }}}
    path.write_bytes(json.dumps(wrapped).encode())
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    monkeypatch.chdir(home)
    return path


def test_end_to_end_url_output_is_unverified_not_strong(antigravity_url_config, capsys):
    from omit_guard import cli

    assert cli.main(["setup", "--check"], stdin_isatty=lambda: False) == 0
    out = capsys.readouterr().out
    assert "wrapped, Unverified" in out and "Strong" not in out
    assert not any(line.strip().startswith("mcp:") for line in out.splitlines())


def written_config_paths(root: Path) -> list[Path]:
    return [path for path in root.rglob("*") if path.is_file() and path.name in CONFIG_NAMES]


def run_install_and_setup_once(simulated_uvx, tmp_path):
    from omit_guard import install

    return install.run_install("claude-code", "user", iter(["n", "y"]).__next__, True)


class SimUvx:
    def __init__(self, cache, temp):
        self.cache = cache
        self.temp = temp


@pytest.fixture
def simulated_uvx(tmp_path, monkeypatch):
    import omit_guard.install as install
    import omit_guard.setup_flow as setup_flow

    cache = tmp_path / "uv-cache"
    temp = tmp_path / "uv-temp"
    tools = tmp_path / "uv-tools"
    for directory in (cache, temp, tools):
        directory.mkdir()
    is_nt = os.name == "nt"
    exe = ".exe" if is_nt else ""
    shim = "omit-guard.cmd" if is_nt else "omit-guard"
    ephemeral_bin = cache / "archive" / "omit-guard-env" / ("Scripts" if is_nt else "bin")
    ephemeral_bin.mkdir(parents=True)
    for name in ("python" + exe, shim, "claude.cmd" if is_nt else "claude"):
        (ephemeral_bin / name).write_bytes(b"")
        if not is_nt:
            (ephemeral_bin / name).chmod(0o755)
    uv_shim = "uv.cmd" if is_nt else "uv"
    (ephemeral_bin / uv_shim).write_bytes(b"")
    if not is_nt:
        (ephemeral_bin / uv_shim).chmod(0o755)
    monkeypatch.setenv("PATH", str(ephemeral_bin) + os.pathsep + os.environ["PATH"])
    persistent_bin = tools / "omit-guard" / ("Scripts" if is_nt else "bin")
    persistent_shim = "omit-guard.exe" if is_nt else "omit-guard"
    monkeypatch.setenv("PATH", os.pathsep.join([str(persistent_bin), os.environ.get("PATH", "")]))

    def fake_run(argv, **kwargs):
        if list(argv[:3]) == ["uv", "tool", "install"]:
            persistent_bin.mkdir(parents=True, exist_ok=True)
            (persistent_bin / ("python" + exe)).write_bytes(b"")
            (persistent_bin / persistent_shim).write_bytes(b"")
            if not is_nt:
                (persistent_bin / persistent_shim).chmod(0o755)
        return subprocess.CompletedProcess(list(argv), 0, "", "")

    monkeypatch.setattr(install, "_run", fake_run)
    monkeypatch.setattr(install, "package_version", lambda: "0.0.0")
    monkeypatch.setattr(install, "_uv_cache_dir", lambda: str(cache))
    monkeypatch.setattr(install, "_uv_tool_dir", lambda: str(tools))
    monkeypatch.setattr(install, "_pipx_home", lambda: "")
    monkeypatch.setattr(install.tempfile, "gettempdir", lambda: str(temp))
    monkeypatch.setattr(install.names, "names_state", lambda: "on")
    monkeypatch.delenv("VIRTUAL_ENV", raising=False)
    home = tmp_path / "home"
    project = home / "claude-project"
    project.mkdir(parents=True)
    (project / ".mcp.json").write_text(json.dumps(JSON_CONFIG), encoding="utf-8")
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.chdir(home)
    monkeypatch.setattr(setup_flow, "tracked_or_unknown", lambda target: False)
    return SimUvx(cache, temp)


def test_simulated_uvx_never_reaches_a_written_config(simulated_uvx, tmp_path):
    result = run_install_and_setup_once(simulated_uvx, tmp_path)
    assert result == 0
    for path in written_config_paths(tmp_path):
        text = path.read_text(encoding="utf-8")
        assert str(simulated_uvx.cache) not in text and str(simulated_uvx.temp) not in text
