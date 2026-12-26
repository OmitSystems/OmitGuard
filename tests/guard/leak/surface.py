import json
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path

from tests.guard.leak.registry import HookMode, HookOutcome, probe_env

_FAKE = Path(__file__).resolve().parents[1] / "proxy" / "fake_server.py"

_SERVER = """
import json, sys, time
from omit_guard import mcp_server
text = sys.stdin.read()
if sys.argv[1] != "normal":
    time.sleep(60)
err, out = mcp_server.handle_call(sys.argv[2], {sys.argv[3]: text}, session_key="h1test")
sys.stdout.write(json.dumps({"err": err, "out": out}))
"""


@dataclass
class Out:
    channels: dict
    code: str
    outcome: HookOutcome


def _prep(home: Path) -> tuple[Path, dict]:
    data = home / "data"
    data.mkdir(parents=True, exist_ok=True)
    if not (data / "names.json").exists():
        (data / "names.json").write_text('{"enabled": false}')
    env = probe_env(data, home=home)
    env["OMIT_GUARD_SESSION"] = "h1test"
    return data, env


def _finish(visible: str, stderr: str, home: Path, code: str = "") -> Out:
    files = tuple(f for f in home.rglob("*") if f.is_file())
    return Out({"result": visible, "stderr": stderr}, code, HookOutcome(visible, stderr, files))


def run_server(text: str, mode: HookMode, home: Path, tool: str = "guard_redact") -> Out:
    _, env = _prep(home)
    arg = "source" if tool == "guard_fetch" else "text"
    try:
        p = subprocess.run(
            [sys.executable, "-c", _SERVER, mode, tool, arg], input=text, capture_output=True,
            text=True, encoding="utf-8", timeout=5 if mode != "normal" else 60, env=env,
        )
    except subprocess.TimeoutExpired:
        return _finish("", "", home)
    visible, code = p.stdout, ""
    if p.stdout:
        r = json.loads(p.stdout)
        code = r["out"] if r["err"] else ""
        visible = r["out"] if r["err"] else r["out"]["text"]
    return _finish(visible, p.stderr, home, code)


def run_proxy(script: dict, mode: HookMode, home: Path, wait: float = 60, extra_env: dict | None = None) -> Out:
    _, env = _prep(home)
    env.update(extra_env or {})
    if mode == "slow":
        script = {**script, "tools/call": [{"$sleep": 30}]}
        env["OMIT_GUARD_PROXY_TIMEOUT"] = "1"
    scratch = tempfile.mkdtemp()
    path = Path(scratch) / "script.json"
    path.write_text(json.dumps(script))
    p = subprocess.Popen(
        [sys.executable, "-m", "omit_guard.proxy", "--host", "generic", "--", sys.executable, str(_FAKE), str(path)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
    )
    req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "t", "arguments": {}}}
    p.stdin.write((json.dumps(req) + "\n").encode())
    p.stdin.flush()
    if mode == "killed":
        time.sleep(0.5)
        p.kill()
    visible = b""
    try:
        if mode == "killed":
            visible = p.stdout.read()
        else:
            visible = p.stdout.readline()
    finally:
        p.kill()
    err = p.stderr.read()
    p.wait()
    shutil.rmtree(scratch, ignore_errors=True)
    text = visible.decode("utf-8", "replace")
    code = ""
    if text.strip():
        r = json.loads(text.splitlines()[0])
        parts = r.get("result", {}).get("content", [])
        if r.get("result", {}).get("isError") and parts:
            code = parts[0]["text"]
        elif "error" in r:
            code = r["error"].get("message", "")
    return _finish(text, err.decode("utf-8", "replace"), home, code)


def call_script(text: str) -> dict:
    return {"tools/call": [{"jsonrpc": "2.0", "id": "$ID", "result": {"content": [{"type": "text", "text": text}]}}]}


def run_surface(kind: str, text: str, home: Path, mode: HookMode = "normal") -> Out:
    if kind == "server":
        return run_server(text, mode, home)
    return run_proxy(call_script(text), mode, home)


def proxy_session(script: dict, requests: list[dict], home: Path) -> tuple[str, str]:
    _, env = _prep(home)
    scratch = tempfile.mkdtemp()
    path = Path(scratch) / "script.json"
    path.write_text(json.dumps(script))
    p = subprocess.Popen(
        [sys.executable, "-m", "omit_guard.proxy", "--host", "generic", "--", sys.executable, str(_FAKE), str(path)],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env,
    )
    try:
        out, err = p.communicate("".join(json.dumps(r) + "\n" for r in requests).encode(), timeout=60)
    finally:
        p.kill()
        shutil.rmtree(scratch, ignore_errors=True)
    return out.decode("utf-8", "replace"), err.decode("utf-8", "replace")
