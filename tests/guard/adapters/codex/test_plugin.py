import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[4]
ADAPTER = ROOT / "packages" / "omit-guard" / "adapters" / "codex"
HOOK = ADAPTER / "hooks" / "pre_tool_use.py"
sys.path.insert(0, str(ADAPTER / "hooks"))
import pre_tool_use as hook  # noqa: E402

REASON = "Use guard_fetch for this source"


def run_raw(stdin, paths_file, tmp_path):
    env = dict(os.environ, OMIT_GUARD_RAW_PATHS=str(paths_file), HOME=str(tmp_path), USERPROFILE=str(tmp_path))
    p = subprocess.run([sys.executable, str(HOOK)], input=stdin, capture_output=True, text=True, encoding="utf-8", env=env)
    return json.loads(p.stdout) if p.stdout else None


def run_hook(tmp_path, config=None, config_text=None, tool_input=None, tool_name="Bash"):
    f = tmp_path / "guard_paths.json"
    if config_text is not None:
        f.write_text(config_text)
    elif config is not None:
        f.write_text(json.dumps(config))
    payload = {"tool_name": tool_name, "tool_input": tool_input, "cwd": str(tmp_path)}
    return run_raw(json.dumps(payload), f, tmp_path)


def cat(p):
    return {"command": f"cat {p}"}


def deny_of(out):
    return bool(out) and out["hookSpecificOutput"]["permissionDecision"] == "deny"


def reason_of(out):
    return out["hookSpecificOutput"]["permissionDecisionReason"]


def test_plugin_json_parses_and_references_skill_and_mcp():
    cfg = json.loads((ADAPTER / "plugin.json").read_text())
    assert (ADAPTER / cfg["skills"] / "guard-fetch" / "SKILL.md").is_file()
    assert (ADAPTER / cfg["mcp"]).is_file()
    assert (ADAPTER / cfg["extensions"]["com.openai"]["hooks"]).is_file()


def test_mcp_json_launches_omit_guard_serve():
    cfg = json.loads((ADAPTER / "mcp.json").read_text())
    assert cfg["mcpServers"]["omit-guard"]["args"][-1] == "serve"


def test_hooks_json_blocks_on_failure():
    h = json.loads((ADAPTER / "hooks" / "hooks.json").read_text())["hooks"]["PreToolUse"][0]["hooks"][0]
    assert h["onFailure"] == "block"


def test_pre_hook_denies_read_of_configured_raw_path(tmp_path):
    out = run_hook(tmp_path, config=[str(tmp_path / "mail")], tool_input=cat(tmp_path / "mail" / "a.eml"))
    assert deny_of(out) and "guard_fetch" in reason_of(out)


def test_deny_reason_is_fixed_and_carries_no_input(tmp_path):
    secret = "SEED-ALPHA-7731"
    out = run_hook(tmp_path, config=[str(tmp_path / "mail")], tool_input=cat(tmp_path / "mail" / secret))
    assert reason_of(out) == REASON == hook.DENY_REASON
    assert secret not in json.dumps(out)


def test_pre_hook_allows_path_outside_config(tmp_path):
    out = run_hook(tmp_path, config=[str(tmp_path / "mail")], tool_input=cat(tmp_path / "other" / "a.txt"))
    assert not deny_of(out)


def test_pre_hook_denies_on_bad_json_and_malformed_config(tmp_path):
    assert deny_of(run_raw("not json", tmp_path / "none.json", tmp_path))
    assert deny_of(run_hook(tmp_path, config_text="{broken", tool_input=cat("x")))
    assert deny_of(run_hook(tmp_path, config_text='{"a": 1}', tool_input=cat("x")))


def test_missing_guard_paths_means_empty_list_not_deny_all(tmp_path):
    assert not deny_of(run_hook(tmp_path, config=None, tool_input=cat(tmp_path / "a.txt")))


def test_pre_hook_skips_guard_tools(tmp_path):
    cfg = [str(tmp_path / "mail")]
    inp = {"path": str(tmp_path / "mail" / "a.eml")}
    assert not deny_of(run_hook(tmp_path, config=cfg, tool_input=inp, tool_name="mcp__omit-guard__guard_fetch"))


@pytest.mark.parametrize("name", ["guard_inbox", "mcp__other__guard_inbox", "mcp__other__guard_fetch", "guard_fetch"])
def test_pre_hook_does_not_skip_foreign_tools(tmp_path, name):
    cfg = [str(tmp_path / "mail")]
    inp = {"path": str(tmp_path / "mail" / "a.eml")}
    assert deny_of(run_hook(tmp_path, config=cfg, tool_input=inp, tool_name=name))


def test_hook_failure_text_is_frozen_string():
    assert hook.FAILED_TEXT == "[omit-guard: redaction failed, content withheld]"


def test_names_missing_hook_zero_raw(tmp_path):
    secret = "Zoe Muller"
    f = tmp_path / "gp.json"
    f.write_text(json.dumps([str(tmp_path / "mail")]))
    env = dict(os.environ, OMIT_GUARD_RAW_PATHS=str(f), OMIT_DATA_DIR=str(tmp_path / "empty"))
    payload = json.dumps({"tool_name": "Bash", "tool_input": cat(tmp_path / "mail" / secret), "cwd": str(tmp_path)})
    p = subprocess.run([sys.executable, str(HOOK)], input=payload, capture_output=True, text=True, encoding="utf-8", env=env)
    assert secret not in p.stdout + p.stderr
    assert reason_of(json.loads(p.stdout)) == REASON


def test_oversize_stdin_denies(tmp_path):
    out = run_raw(" " * (hook.MAX_HOOK_BYTES + 10), tmp_path / "none.json", tmp_path)
    assert deny_of(out) and reason_of(out) == REASON


def test_guard_fetch_result_not_altered_by_adapter():
    assert "PostToolUse" not in (ADAPTER / "hooks" / "hooks.json").read_text()


@pytest.mark.skipif(os.name != "nt", reason="Windows path rules")
def test_pre_hook_path_matching_is_case_and_separator_insensitive_on_windows(tmp_path):
    root = str(tmp_path / "Mail")
    alt = (str(tmp_path).lower() + "/mail/A.EML").replace("\\", "/")
    assert deny_of(run_hook(tmp_path, config=[root], tool_input=cat(alt)))


def test_skill_states_advisory_and_that_shell_can_bypass():
    text = (ADAPTER / "skills" / "guard-fetch" / "SKILL.md").read_text()
    assert "Unverified" in text and "shell" in text


def test_readme_says_missing_guard_paths_file_blocks_nothing():
    assert "the hook allows every path and nothing is blocked" in (ADAPTER / "README.md").read_text()


def test_readme_install_line_matches_v4_command():
    assert "codex plugin marketplace add" in (ADAPTER / "README.md").read_text()


def test_adapter_imports_only_api():
    src = "".join(p.read_text() for p in (ADAPTER / "hooks").glob("*.py"))
    for banned in ("api.trace", "trace_all", "policy_remove", "omit.core", "omit_guard"):
        assert banned not in src


def test_no_dash_or_arrow_characters():
    bad = re.compile("[\u2013\u2014\u2192\u2190\u21d2]")
    for p in list(ADAPTER.rglob("*")) + [Path(__file__), ROOT / "tests/guard/leak/hosts/codex.py"]:
        if p.is_file() and p.suffix in {".py", ".json", ".md"}:
            assert not bad.search(p.read_text(encoding="utf-8")), p
