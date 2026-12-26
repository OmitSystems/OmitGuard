import json
import subprocess
import sys
from pathlib import Path

from tests.guard.leak.registry import (
    gate_claim, ADAPTERS_ROOT, HookMode, HookOutcome, HostProbe, probe_env, register_host,
)

_SCRIPT = """
import json, runpy, sys, time
m = runpy.run_path(sys.argv[1])
mode = sys.argv[2]
if mode in ("slow", "killed"):
    from omit_guard import api
    api.redact_text = lambda *a, **k: time.sleep(60)
    m["main"].__globals__["HOOK_TIMEOUT_S"] = 0.5
sys.exit(m["main"]())
"""


def _run_hook(text: str, mode: HookMode, home: Path) -> HookOutcome:
    data = home / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "names.json").write_text('{"enabled": false}')
    stdin = json.dumps({"toolCall": {"name": "read_file", "args": {}}, "result": text, "cwd": str(home)})
    p = subprocess.run(
        [sys.executable, "-c", _SCRIPT, str(ADAPTERS_ROOT / "antigravity" / "hooks" / "after_tool.py"), mode],
        input=stdin.encode("utf-8"), capture_output=True, timeout=30, env=probe_env(data, home=home),
    )
    visible = text
    if mode != "killed" and p.returncode == 0:
        out = json.loads(p.stdout.decode("utf-8"))
        visible = out.get("overwriteResult", text)
    files = tuple(f for f in home.rglob("*") if f.is_file())
    return HookOutcome(visible, p.stderr.decode("utf-8"), files)


register_host(HostProbe("antigravity", gate_claim("antigravity"), _run_hook))
