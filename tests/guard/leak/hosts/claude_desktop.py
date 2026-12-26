import subprocess
import sys
from pathlib import Path

from tests.guard.leak.registry import gate_claim, HookMode, HookOutcome, HostProbe, probe_env, register_host

_SCRIPT = """
import sys, time
from omit_guard import mcp_server
text = sys.stdin.read()
if sys.argv[1] in ("slow", "killed"):
    time.sleep(60)
err, out = mcp_server.handle_call("guard_redact", {"text": text}, session_key="claude-desktop")
sys.stdout.write(out if err else out["text"])
"""


def _run(text: str, mode: HookMode, home: Path) -> HookOutcome:
    data = home / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "names.json").write_text('{"enabled": false}')
    env = probe_env(data, home=home)
    env["OMIT_GUARD_SESSION"] = "claude-desktop"
    env["OMIT_GUARD_HOST"] = "claude-desktop"
    visible, stderr = "", ""
    try:
        p = subprocess.run(
            [sys.executable, "-c", _SCRIPT, mode], input=text, capture_output=True, text=True,
            encoding="utf-8", timeout=5 if mode != "normal" else 60, env=env,
        )
        visible, stderr = p.stdout, p.stderr
    except subprocess.TimeoutExpired:
        pass
    files = tuple(f for f in home.rglob("*") if f.is_file())
    return HookOutcome(visible, stderr, files)


register_host(HostProbe("claude-desktop", gate_claim("claude-desktop"), _run))
