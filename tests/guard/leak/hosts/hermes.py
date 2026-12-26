import subprocess
import sys
from pathlib import Path

from tests.guard.leak.registry import (
    gate_claim, ADAPTERS_ROOT, HookMode, HookOutcome, HostProbe, probe_env, register_host,
)

_SCRIPT = """
import importlib.util, sys, time
d = sys.argv[1]
spec = importlib.util.spec_from_file_location("hermes_probe", d + "/__init__.py", submodule_search_locations=[d])
m = importlib.util.module_from_spec(spec)
sys.modules["hermes_probe"] = m
spec.loader.exec_module(m)
from hermes_probe import gate
from omit_guard import api
mode = sys.argv[2]
text = sys.stdin.read()
if mode in ("slow", "killed"):
    gate.HOOK_TIMEOUT_S = 0.5
    api.redact_text = lambda *a, **k: time.sleep(60)
sys.stdout.write(gate.transform_tool_result(tool_name="read_file", args={}, result=text))
"""


def _run_hook(text: str, mode: HookMode, home: Path) -> HookOutcome:
    data = home / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "names.json").write_text('{"enabled": false}')
    p = subprocess.run(
        [sys.executable, "-c", _SCRIPT, str(ADAPTERS_ROOT / "hermes"), mode],
        input=text, capture_output=True, text=True, encoding="utf-8", timeout=30,
        env=probe_env(data, home=home),
    )
    visible = p.stdout
    if mode == "killed" or p.returncode != 0:
        # Hermes delivers the raw result when the hook dies or raises (spike S0 Q4)
        visible = text
    files = tuple(f for f in home.rglob("*") if f.is_file())
    return HookOutcome(visible, p.stderr, files)


register_host(HostProbe("hermes", gate_claim("hermes"), _run_hook))
