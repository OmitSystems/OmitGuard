import importlib.util
import io
import json
import os
import pathlib
import subprocess
import sys
import time

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
ADAPTER_ROOT = REPO / "packages" / "omit-guard" / "adapters" / "claude"
HOOKS = ADAPTER_ROOT / "hooks" / "hooks.json"
NUDGE = ADAPTER_ROOT / "hooks" / "session_start.py"
MODEL_META = ("models", "en_core_web_md-3.8.0", "en_core_web_md", "meta.json")


def payload(text, tool="Read"):
    return json.dumps({"tool_name": tool, "tool_response": {
        "type": "text", "file": {"filePath": "f.txt", "content": text}}})


@pytest.fixture
def session_start(tmp_path, monkeypatch):
    monkeypatch.setenv("OMIT_DATA_DIR", str(tmp_path))
    spec = importlib.util.spec_from_file_location("session_start_hook", NUDGE)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def write_healthy_names(tmp_path):
    (tmp_path / "names.json").write_text('{"enabled": true}', encoding="utf-8")
    meta = tmp_path.joinpath(*MODEL_META)
    meta.parent.mkdir(parents=True, exist_ok=True)
    meta.write_text('{"version": "3.8.0"}', encoding="utf-8")


def write_names_missing(tmp_path):
    (tmp_path / "names.json").write_text('{"enabled": true}', encoding="utf-8")


def write_state(tmp_path, unwrapped=0, declined=0):
    (tmp_path / "setup-state.json").write_text(json.dumps(
        {"unwrapped": unwrapped, "declined": declined, "timestamp": "t"}), encoding="utf-8")


def write_healthy_state(tmp_path):
    write_healthy_names(tmp_path)
    write_state(tmp_path, 0, 0)


def run_cold_nudge_five_times(tmp_path):
    write_healthy_state(tmp_path)
    env = dict(os.environ, OMIT_DATA_DIR=str(tmp_path))
    elapsed = []
    for _ in range(5):
        start = time.perf_counter()
        subprocess.run([sys.executable, str(NUDGE)], env=env, capture_output=True, check=False)
        elapsed.append(time.perf_counter() - start)
    return elapsed


def test_hooks_json_has_no_bare_python_and_uses_exec_form():
    hooks = json.loads(HOOKS.read_text(encoding="utf-8"))["hooks"]
    entries = [entry for event in hooks.values() for group in event for entry in group["hooks"]]
    assert all(entry["command"] == "omit-guard" for entry in entries)
    assert all(entry["args"][0] == "hook" for entry in entries)
    assert all("python" not in entry["command"].lower() for entry in entries)
    assert any(entry["args"] == ["hook", "session-start"] for entry in entries)


def test_nudge_is_silent_when_healthy(session_start, tmp_path, capsys):
    write_healthy_state(tmp_path)
    session_start.main()
    assert capsys.readouterr().out == ""


def test_nudge_prints_one_fixed_line_for_each_problem(session_start, tmp_path, capsys):
    write_names_missing(tmp_path)
    session_start.main()
    assert capsys.readouterr().out == "omit-guard: names model missing, run omit-guard setup\n"
    write_healthy_names(tmp_path)
    write_state(tmp_path, unwrapped=2, declined=1)
    session_start.main()
    assert capsys.readouterr().out == "omit-guard: unwrapped MCP servers remain, run omit-guard setup\n"


def test_nudge_any_error_is_silent_and_never_echoes_config(session_start, tmp_path, capsys):
    (tmp_path / "names.json").write_text('{"enabled":true,"secret":"do-not-print"}', encoding="utf-8")
    (tmp_path / "setup-state.json").write_text('{"unwrapped": "bad", "secret": "do-not-print"}', encoding="utf-8")
    session_start.main()
    assert capsys.readouterr().out == ""


def test_nudge_cold_start_budget(tmp_path):
    elapsed = run_cold_nudge_five_times(tmp_path)
    assert max(elapsed) < 0.75


def test_post_hook_subcommand_matches_existing_behavior(monkeypatch, capsys):
    from omit_guard import hook
    monkeypatch.setenv("CLAUDE_PLUGIN_ROOT", str(ADAPTER_ROOT))
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(payload("mail bob@example.com").encode("utf-8")), encoding="utf-8"))
    assert hook.main(["post-tool-use"]) == 0
    out = capsys.readouterr()
    assert "bob@example.com" not in out.out + out.err and "<EMAIL_ADDRESS_1>" in out.out


def run_on_real_pipe(argv, data):
    env = dict(os.environ, PYTHONPATH=str(REPO / "packages" / "omit-guard" / "src"),
               CLAUDE_PLUGIN_ROOT=str(ADAPTER_ROOT))
    env.pop("PYTHONUTF8", None)
    env.pop("PYTHONIOENCODING", None)
    return subprocess.run([sys.executable, *argv], input=data, env=env, capture_output=True, timeout=60)


def test_post_hook_reads_utf8_from_a_real_pipe():
    text = "Jos\u00e9 \u201d \u0101 mail bob@example.com"
    data = json.dumps({"tool_name": "Read", "tool_response": text}, ensure_ascii=False).encode("utf-8")
    proc = run_on_real_pipe(["-m", "omit_guard.hook", "post-tool-use"], data)
    out = json.loads(proc.stdout)["hookSpecificOutput"]["updatedToolOutput"]
    assert proc.returncode == 0
    assert "Jos\u00e9 \u201d \u0101 mail <EMAIL_ADDRESS_1>" in out


def test_nudge_treats_missing_names_file_as_names_enabled(session_start, tmp_path, capsys):
    (tmp_path / "names.json").unlink()
    session_start.main()
    assert capsys.readouterr().out == "omit-guard: names model missing, run omit-guard setup\n"
