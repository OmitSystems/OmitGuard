import json
import subprocess
import sys
import time
from pathlib import Path

from tests.guard.leak.registry import (
    gate_claim, ADAPTERS_ROOT, HookMode, HookOutcome, HostProbe, probe_env, register_host,
)

_HOOK = ADAPTERS_ROOT / "copilot" / "hooks" / "post_tool_use.py"
_SLOW = """
import runpy, sys, time
from omit_guard import api
api.redact_text = lambda *a, **k: time.sleep(60)
runpy.run_path(sys.argv[1], run_name="__main__")
"""


def _run_hook(text: str, mode: HookMode, home: Path) -> HookOutcome:
    data = home / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "names.json").write_text('{"enabled": false}')
    payload = json.dumps({"sessionId": "s", "cwd": str(home), "toolName": "view",
                          "toolResult": {"resultType": "success", "textResultForLlm": text}})
    cmd = [sys.executable, str(_HOOK)] if mode == "normal" else [sys.executable, "-c", _SLOW, str(_HOOK)]
    visible, stderr = text, ""
    try:
        p = subprocess.run(cmd, input=payload, capture_output=True, text=True, encoding="utf-8",
                           timeout=30 if mode == "normal" else 2, env=probe_env(data, home=home))
        stderr = p.stderr
        if p.returncode == 0 and mode != "killed":
            try:
                visible = json.loads(p.stdout)["modifiedResult"]["textResultForLlm"]
            except (ValueError, KeyError):
                pass
    except subprocess.TimeoutExpired as e:
        stderr = (e.stderr or b"").decode("utf-8", "replace") if isinstance(e.stderr, bytes) else (e.stderr or "")
    files = tuple(f for f in home.rglob("*") if f.is_file())
    return HookOutcome(visible, stderr, files)


register_host(HostProbe("copilot", gate_claim("copilot-cli"), _run_hook))
