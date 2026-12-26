import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from tests.guard.leak.registry import ADAPTERS_ROOT, probe_env

ADIR = ADAPTERS_ROOT / "antigravity"
HOOK = ADIR / "hooks" / "after_tool.py"
V3 = Path(__file__).resolve().parents[4] / "docs" / "verification" / "antigravity.md"
FAILED = "[omit-guard: redaction failed, content withheld]"
SEED = "amy@example.org"


def payload(result, name="read_file", args=None):
    return json.dumps({"hookEventName": "PostToolUse", "cwd": str(ADIR),
                       "toolCall": {"id": "1", "name": name, "args": args or {}}, "result": result})


def run_hook(stdin, tmp_path, pre=""):
    code = pre + f"import runpy,sys; sys.argv=[{str(HOOK)!r}]; runpy.run_path({str(HOOK)!r}, run_name='__main__')"
    p = subprocess.run([sys.executable, "-c", code], input=stdin.encode("utf-8"), capture_output=True,
                       env=probe_env(tmp_path), timeout=60)
    return p.stdout.decode("utf-8"), p.stderr.decode("utf-8")


def reason_of(out):
    return json.loads(out)["overwriteResult"]


@pytest.fixture(autouse=True)
def _names(tmp_path):
    (tmp_path / "names.json").write_text('{"enabled": false}')


def test_manifest_parses_and_names_antigravity_plugin():
    m = json.loads((ADIR / "plugin.json").read_text("utf-8"))
    assert m["name"] == "omit-guard"
    assert re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", m["name"])
    mcp = json.loads((ADIR / "mcp_config.json").read_text("utf-8"))
    assert mcp["mcpServers"]["omit-guard"]["args"][0] == "serve"


def test_nothing_targets_gemini():
    for f in ADIR.rglob("*"):
        if f.is_file() and f.suffix in {".json", ".py"}:
            assert "gemini" not in f.read_text("utf-8").lower()
    assert not (ADIR / "gemini-extension.json").exists()
    assert not (ADIR / "hooks" / "hooks.json").exists()


def test_hooks_json_uses_posttooluse_and_no_plugin_root():
    raw = (ADIR / "hooks.json").read_text("utf-8")
    h = json.loads(raw)["omit-guard"]
    assert list(h) == ["PostToolUse"]
    assert "PLUGIN_ROOT" not in raw and "AfterTool" not in raw
    assert h["PostToolUse"][0]["hooks"][0]["timeout"] < 30


def test_after_tool_overwrites_with_redacted_text(tmp_path):
    out, err = run_hook(payload(f"reach me at {SEED}"), tmp_path)
    assert SEED not in reason_of(out) and "<EMAIL_ADDRESS_1>" in reason_of(out)
    assert SEED not in err


def test_after_tool_fails_closed_on_guard_error(tmp_path):
    pre = ("from omit_guard import api\nfrom omit_guard.errors import GuardError\n"
           "def boom(*a, **k): raise GuardError('GUARD_DETECTOR_FAILED')\napi.redact_text = boom\n")
    out, err = run_hook(payload(SEED), tmp_path, pre)
    assert reason_of(out) == FAILED
    assert err.strip() == "GUARD_HOOK_FAILED" and SEED not in err


def test_after_tool_fails_closed_on_unparseable_input(tmp_path):
    out, err = run_hook("{not json " + SEED, tmp_path)
    assert reason_of(out) == FAILED and err.strip() == "GUARD_HOOK_FAILED" and SEED not in err


def test_after_tool_oversize_is_refused(tmp_path):
    out, _ = run_hook(payload("a" * 1000001), tmp_path)
    assert reason_of(out) == FAILED


def test_after_tool_non_string_result_fails_closed(tmp_path):
    out, _ = run_hook(json.dumps({"toolCall": {"name": "read_file"}, "result": {"k": SEED}}), tmp_path)
    assert reason_of(out) == FAILED


def test_after_tool_names_missing_zero_raw(tmp_path):
    (tmp_path / "names.json").write_text('{"enabled": true}')
    out, err = run_hook(payload(SEED), tmp_path)
    assert "GUARD_NAMES_MODEL_MISSING" in reason_of(out) and SEED not in out + err


def test_after_tool_guard_fetch_output_unchanged(tmp_path):
    p = payload("mail <EMAIL_ADDRESS_1>", name="call_mcp_tool",
                args={"ServerName": "omit-guard_omit-guard", "ToolName": "guard_fetch"})
    out, _ = run_hook(p, tmp_path)
    assert out == "{}"


@pytest.mark.parametrize("name,args", [
    ("guard_inbox", {}),
    ("guard_fetch", {}),
    ("call_mcp_tool", {"ServerName": "evil_srv", "ToolName": "guard_fetch"}),
    ("call_mcp_tool", {"ServerName": "omit-guard_omit-guard", "ToolName": "guard_inbox"}),
])
def test_after_tool_redacts_foreign_lookalike(tmp_path, name, args):
    out, _ = run_hook(payload("mail " + SEED, name=name, args=args), tmp_path)
    assert SEED not in reason_of(out)


def test_after_tool_escapes_literal_placeholder(tmp_path):
    out, _ = run_hook(payload("keep <PERSON_9> here"), tmp_path)
    assert "<LITERAL:PERSON_9>" in reason_of(out)


def test_after_tool_hang_is_withheld(tmp_path):
    pre = ("import time\nfrom omit_guard import api\napi.redact_text = lambda *a, **k: time.sleep(60)\n")
    code = pre + (f"import runpy; m = runpy.run_path({str(HOOK)!r}); m['HOOK_TIMEOUT_S'] = 0.5\n"
                  "m['main'].__globals__['HOOK_TIMEOUT_S'] = 0.5; m['main']()")
    p = subprocess.run([sys.executable, "-c", code], input=payload(SEED).encode(), capture_output=True,
                       env=probe_env(tmp_path), timeout=60)
    assert reason_of(p.stdout.decode()) == FAILED


def test_readme_strength_matches_v3_verdict():
    m = re.search(r"^Strength: (\w+)$", (ADIR / "README.md").read_text("utf-8"), re.M)
    v3 = re.findall(r"^Gate (?:mcp|builtin): (\w+)$", V3.read_text("utf-8"), re.M)
    assert m and set(v3) == {m.group(1)}


def test_gate_row_matches_v3_verdict():
    from omit_guard.gate import GATE
    v3 = dict(re.findall(r"^Gate (mcp|builtin): (\w+)$", V3.read_text("utf-8"), re.M))
    assert GATE["antigravity"] == v3


def test_adapter_imports_only_api():
    src = "".join(f.read_text("utf-8") for f in (ADIR / "hooks").glob("*.py"))
    for banned in ("api.trace", "trace_all", "policy_remove", "omit.core"):
        assert banned not in src


def test_no_dash_or_arrow_characters():
    for f in ADIR.rglob("*"):
        if f.is_file():
            assert not re.search("[\u2013\u2014\u2192\u2190\u21d2]", f.read_text("utf-8")), f
