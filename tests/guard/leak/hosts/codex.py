import json
import subprocess
import sys
from pathlib import Path

from tests.guard.leak.registry import gate_claim, ADAPTERS_ROOT, HookMode, HookOutcome, HostProbe, probe_env, register_host

_HOOK = ADAPTERS_ROOT / "codex" / "hooks" / "pre_tool_use.py"


def _run_hook(text: str, mode: HookMode, home: Path) -> HookOutcome:
    data = home / "data"
    data.mkdir(parents=True, exist_ok=True)
    raw = home / "mail" / "inbox.txt"
    raw.parent.mkdir(parents=True, exist_ok=True)
    guard = home / "guard_paths.json"
    guard.write_text(json.dumps([str(raw.parent)]), encoding="utf-8")
    payload = json.dumps({"tool_name": "Bash", "tool_input": {"command": f"cat {raw}"}, "cwd": str(home)})
    env = probe_env(data, home=home)
    env["OMIT_GUARD_RAW_PATHS"] = str(guard)
    p = subprocess.run([sys.executable, str(_HOOK)], input=payload, capture_output=True,
                       text=True, encoding="utf-8", timeout=30, env=env)
    denied = p.returncode == 0 and "deny" in p.stdout
    visible = p.stdout and json.loads(p.stdout)["hookSpecificOutput"]["permissionDecisionReason"] if denied else text
    if mode == "killed":
        visible = text
    return HookOutcome(visible, p.stderr, tuple(f for f in home.rglob("*") if f.is_file() and f != raw))


register_host(HostProbe("codex", gate_claim("codex"), _run_hook, redacts_in_hook=False))
