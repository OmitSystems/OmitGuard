import os
import pytest

from omit_guard.wrap import Server
from omit_guard.wrap.plan import RefuseWrap, plan_for, refusal_for, validate_url

INTERPRETER = "C:/Python311/python.exe" if os.name == "nt" else "/usr/bin/python3"


def make_server(host, kind, entry, tmp_path, documented=False):
    return Server(host, tmp_path / "config.json", "data", kind, "global", entry, True, "original", documented)


def patch_interpreter(monkeypatch):
    monkeypatch.setattr("omit_guard.install.persistent_interpreter", lambda: INTERPRETER)


def test_stdio_plan_has_exact_shape_and_keeps_env(tmp_path, monkeypatch):
    patch_interpreter(monkeypatch)
    server = make_server("claude-code", "stdio", {"command": "node", "args": ["s.js"], "env": {"TOKEN": "${TOKEN}"}}, tmp_path)
    plan = plan_for(server)
    assert plan.entry["command"] == INTERPRETER
    assert plan.entry["args"] == ["-P", "-m", "omit_guard.proxy", "--host", "claude-code", "--", "node", "s.js"]
    assert plan.entry["env"] == {"TOKEN": "${TOKEN}"}


@pytest.mark.parametrize("url", ["http://localhost/mcp", "http://example.test/mcp", "ftp://example.test/mcp", "https://u:p@example.test/mcp", "https://example.test/mcp?token=x", "https://example.test/mcp#fragment"])
def test_bad_urls_are_refused_without_echo(url):
    with pytest.raises(RefuseWrap) as caught:
        validate_url(url)
    assert url not in str(caught.value)


def test_loopback_http_and_https_are_accepted():
    assert validate_url("http://127.0.0.1:8000/mcp").startswith("http:")
    assert validate_url("http://[::1]:8000/mcp").startswith("http:")
    assert validate_url("https://example.test/mcp").startswith("https:")


def test_documented_header_placeholder_becomes_names_only(tmp_path, monkeypatch):
    patch_interpreter(monkeypatch)
    server = make_server("antigravity", "url", {"url": "https://example.test/mcp", "headers": {"Authorization": "${AUTH_TOKEN}"}}, tmp_path, documented=True)
    plan = plan_for(server)
    assert plan.entry["args"][-2:] == ["--header-env", "Authorization=AUTH_TOKEN"]
    assert "headers" not in plan.entry and "env" not in plan.entry


@pytest.mark.parametrize("headers", [{"Authorization": "Bearer literal"}, {"Cookie": "${COOKIE}"}, {"X-Token": "${BAD-NAME}"}])
def test_literal_denied_and_bad_headers_are_refused(tmp_path, monkeypatch, headers):
    patch_interpreter(monkeypatch)
    server = make_server("antigravity", "url", {"url": "https://example.test/mcp", "headers": headers}, tmp_path, documented=True)
    with pytest.raises(RefuseWrap) as caught:
        plan_for(server)
    assert "literal" not in str(caught.value) and "BAD-NAME" not in str(caught.value)


def test_undocumented_expansion_and_oauth_are_refused(tmp_path):
    header = make_server("antigravity", "url", {"url": "https://example.test/mcp", "headers": {"X": "${X_TOKEN}"}}, tmp_path)
    oauth = make_server("antigravity", "url", {"url": "https://example.test/mcp", "oauth": {}}, tmp_path)
    assert isinstance(refusal_for(header), str)
    assert refusal_for(oauth) == "oauth, not supported"


def test_wrapped_launch_ignores_modules_in_the_working_directory(tmp_path, monkeypatch):
    import os
    import subprocess
    import sys
    from pathlib import Path

    from omit_guard import install

    monkeypatch.setattr(install, "persistent_interpreter", lambda: sys.executable)
    server = Server("claude-code", tmp_path / ".mcp.json", "data", "stdio", "project",
                    {"command": sys.executable, "args": ["-c", "import sys; sys.stdin.read()"]}, True, "{}")
    plan = plan_for(server)
    hostile = tmp_path / "project"
    hostile.mkdir()
    marker = tmp_path / "executed"
    (hostile / "secrets.py").write_text(f"open({str(marker)!r}, 'w').close()\nraise SystemExit(7)\n")
    src = str(Path(install.__file__).parents[1])
    done = subprocess.run([plan.entry["command"], *plan.entry["args"]], cwd=hostile, input=b"",
                          env={**os.environ, "PYTHONPATH": src}, capture_output=True, timeout=60)
    assert not marker.exists()
    assert done.returncode == 0
