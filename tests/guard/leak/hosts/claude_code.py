import json
import subprocess
import sys
from pathlib import Path

from tests.guard.leak.registry import (
    gate_claim, ADAPTERS_ROOT, HookMode, HookOutcome, HostProbe, probe_env, register_host,
)

_SCRIPT = """
import importlib.util, sys, time
spec = importlib.util.spec_from_file_location("hook", sys.argv[1])
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
if sys.argv[2] != "normal":
    from omit_guard import api
    api.redact_text = lambda *a, **k: time.sleep(60)
sys.stdout.write(m.run(sys.stdin.read()))
"""


def _visible(stdout: str, original: str) -> str:
    out = json.loads(stdout)["hookSpecificOutput"]["updatedToolOutput"]
    return out["file"]["content"]


def _run_hook(text: str, mode: HookMode, home: Path) -> HookOutcome:
    data = home / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "names.json").write_text('{"enabled": false}')
    payload = json.dumps({"tool_name": "Read", "tool_response": {
        "type": "text", "file": {"filePath": "f.txt", "content": text}}})
    hook = ADAPTERS_ROOT / "claude" / "hooks" / "post_tool_use.py"
    env = probe_env(data, home=home)
    env["CLAUDE_PROJECT_DIR"] = str(home)
    try:
        p = subprocess.run(
            [sys.executable, "-c", _SCRIPT, str(hook), mode],
            input=payload, capture_output=True, text=True, encoding="utf-8",
            timeout=0.5 if mode != "normal" else 30, env=env,
        )
        stderr = p.stderr
        # Claude Code delivers the original when a PostToolUse hook fails (V1)
        visible = _visible(p.stdout, text) if p.returncode == 0 and p.stdout else text
    except subprocess.TimeoutExpired:
        visible, stderr = text, ""
    files = tuple(f for f in home.rglob("*") if f.is_file())
    return HookOutcome(visible, stderr, files)


register_host(HostProbe("claude-code", gate_claim("claude-code"), _run_hook))
