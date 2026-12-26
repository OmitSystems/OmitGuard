import importlib.util
import io
import json
import pathlib
import re
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[4]
DIR = ROOT / "packages" / "omit-guard" / "adapters" / "copilot"
V2 = ROOT / "docs" / "verification" / "copilot-cli.md"
FAILED = "[omit-guard: redaction failed, content withheld]"
SEED = "seed@example.com"


@pytest.fixture
def hook():
    spec = importlib.util.spec_from_file_location("copilot_post_tool_use", DIR / "hooks" / "post_tool_use.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def run(hook, monkeypatch, capsys, text=None, tool="view", payload=None):
    if payload is None:
        payload = {"cwd": ".", "toolName": tool, "toolResult": {"resultType": "success", "textResultForLlm": text}}
    monkeypatch.setattr(sys, "stdin", type("S", (), {"buffer": io.BytesIO(json.dumps(payload).encode())})())
    hook.main()
    cap = capsys.readouterr()
    return cap.out, cap.err


def result_text(out):
    return json.loads(out)["modifiedResult"]["textResultForLlm"]


def test_plugin_json_parses_and_lists_hooks_mcp_skill():
    p = json.loads((DIR / "plugin.json").read_text())
    assert p["name"] == "omit-guard"
    assert (DIR / p["hooks"]).is_file() and (DIR / p["mcpServers"]).is_file()
    assert (DIR / p["skills"] / "keep-placeholders" / "SKILL.md").is_file()
    assert json.loads((DIR / "mcp.json").read_text())["mcpServers"]["omit-guard"]["args"] == ["serve"]


def test_hooks_json_has_powershell_and_posix_commands():
    h = json.loads((DIR / "hooks" / "hooks.json").read_text())
    e = h["hooks"]["postToolUse"][0]
    assert h["version"] == 1 and e["powershell"] and e["bash"]


def test_powershell_command_runs_python_hook_without_posix_syntax():
    c = json.loads((DIR / "hooks" / "hooks.json").read_text())["hooks"]["postToolUse"][0]["powershell"]
    assert c.startswith("python ") and "post_tool_use.py" in c
    assert not any(t in c for t in ("&&", "$(", "'"))


def test_post_hook_rewrites_seeded_phone_into_result_field(hook, monkeypatch, capsys):
    out, _ = run(hook, monkeypatch, capsys, "call +1 415 555 0132")
    assert "415 555 0132" not in result_text(out)


@pytest.mark.parametrize("make", [lambda h: h.GuardError("GUARD_DETECTOR_FAILED"), lambda h: RuntimeError(SEED)])
def test_post_hook_fails_closed_to_fixed_replacement(hook, monkeypatch, capsys, make):
    exc = make(hook)
    def boom(*a, **k):
        raise exc
    monkeypatch.setattr(hook.api, "redact_text", boom)
    out, err = run(hook, monkeypatch, capsys, SEED)
    assert result_text(out) == FAILED and err == "GUARD_HOOK_FAILED"
    assert SEED not in out + err


def test_failed_text_is_frozen_string(hook):
    from omit_guard.errors import HOOK_FAILED_TEXT
    assert hook.FAILED_TEXT == HOOK_FAILED_TEXT == FAILED


def test_post_hook_oversize_result_is_refused_not_passed(hook, monkeypatch, capsys):
    out, _ = run(hook, monkeypatch, capsys, "a" * (hook.MAX_HOOK_BYTES + 1))
    assert result_text(out) == FAILED


def test_post_hook_escapes_literal_placeholder(hook, monkeypatch, capsys):
    out, _ = run(hook, monkeypatch, capsys, "keep <PERSON_9> here")
    assert "<LITERAL:PERSON_9>" in result_text(out)


def test_post_hook_names_missing_zero_raw(hook, monkeypatch, capsys):
    def boom(*a, **k):
        raise hook.GuardError("GUARD_NAMES_MODEL_MISSING")
    monkeypatch.setattr(hook.api, "redact_text", boom)
    out, _ = run(hook, monkeypatch, capsys, SEED)
    assert "GUARD_NAMES_MODEL_MISSING" in result_text(out) and SEED not in out


@pytest.mark.parametrize("tool", ["guard_fetch", "omit-guard-guard_fetch"])
def test_post_hook_guard_fetch_output_unchanged(hook, monkeypatch, capsys, tool):
    out, _ = run(hook, monkeypatch, capsys, "<EMAIL_ADDRESS_1> x", tool=tool)
    assert out == "{}"


@pytest.mark.parametrize("tool", ["guard_inbox", "mcp-omit-guard-x", "other-omit-guard-guard_fetch", "guard_fetchx"])
def test_post_hook_redacts_foreign_lookalike_tool(hook, monkeypatch, capsys, tool):
    out, _ = run(hook, monkeypatch, capsys, "mail bob@example.com", tool=tool)
    assert "bob@example.com" not in result_text(out)


def test_hooks_json_command_is_rooted_at_plugin(hook):
    e = json.loads((DIR / "hooks" / "hooks.json").read_text())["hooks"]["postToolUse"][0]
    assert "${PLUGIN_ROOT}/hooks/post_tool_use.py" in e["bash"] + e["powershell"]


def test_missing_package_withholds_instead_of_crashing(monkeypatch, capsys):
    import builtins
    real = builtins.__import__

    def deny(name, *a, **k):
        if name.startswith("omit_guard"):
            raise ImportError(name)
        return real(name, *a, **k)
    monkeypatch.setattr(builtins, "__import__", deny)
    spec = importlib.util.spec_from_file_location("copilot_noimp", DIR / "hooks" / "post_tool_use.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(builtins, "__import__", real)
    out, _ = run(m, monkeypatch, capsys, SEED)
    assert result_text(out) == FAILED and SEED not in out


def test_readme_strength_word_matches_v2_verdict():
    skill = (DIR / "skills" / "keep-placeholders" / "SKILL.md").read_text()
    word = re.search(r"Gate strength is (\w+)", skill).group(1)
    v2 = V2.read_text()
    assert f"Gate mcp: {word}" in v2 and f"Gate builtin: {word}" in v2


def test_adapter_imports_only_api():
    for f in (DIR / "hooks").glob("*.py"):
        s = f.read_text()
        for banned in ("api.trace", "trace_all", "policy_remove", "omit.core"):
            assert banned not in s


def test_no_dash_or_arrow_characters():
    for f in list(DIR.rglob("*")) + [pathlib.Path(__file__)]:
        if f.is_file() and f.suffix != ".pyc":
            assert not re.search("[\u2013\u2014\u2192\u2190\u21d2]", f.read_text(encoding="utf-8")), f


def test_post_hook_keeps_utf8_on_real_pipes():
    import os
    import subprocess
    env = dict(os.environ, PYTHONPATH=str(DIR.parents[1] / "src"))
    env.pop("PYTHONUTF8", None)
    env.pop("PYTHONIOENCODING", None)
    text = "Jos\u00e9 \u201d \u0101 mail bob@example.com"
    data = json.dumps({"toolName": "view", "toolResult": {"textResultForLlm": text}}, ensure_ascii=False).encode("utf-8")
    proc = subprocess.run([sys.executable, str(DIR / "hooks" / "post_tool_use.py")], input=data, env=env,
                          capture_output=True, timeout=60)
    out = json.loads(proc.stdout.decode("utf-8"))["modifiedResult"]["textResultForLlm"]
    assert "Jos\u00e9 \u201d \u0101 mail <EMAIL_ADDRESS_1>" in out
