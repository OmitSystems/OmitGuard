import json
import subprocess
import sys
import time
from pathlib import Path

from tests.guard.leak.registry import HookMode, HookOutcome, HostProbe, probe_env, register_host
from tests.guard.proxy.fake_http_server import FakeHttpServer

_TIMEOUT_ENV = "OMIT_GUARD_PROXY_TIMEOUT"
_LAUNCH = "from omit_guard.proxy import main; main()"


def prepare(home: Path) -> dict[str, str]:
    data = home / "data"
    data.mkdir(parents=True, exist_ok=True)
    if not (data / "names.json").exists():
        (data / "names.json").write_text('{"enabled": false}')
    env = probe_env(data, home=home)
    env["OMIT_GUARD_SESSION"] = "h1url"
    return env


def spawn(url: str, request: dict, mode: HookMode, env: dict[str, str], home: Path,
          headers_env: tuple[tuple[str, str], ...] = ()) -> HookOutcome:
    argv = [sys.executable, "-c", _LAUNCH, "--host", "generic", "--url", url]
    for name, var in headers_env:
        argv += ["--header-env", f"{name}={var}"]
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, env=env)
    try:
        p.stdin.write((json.dumps(request) + "\n").encode())
        p.stdin.flush()
        if mode == "killed":
            time.sleep(0.5)
            p.kill()
            out = p.stdout.read()
        else:
            out = p.stdout.readline()
    finally:
        p.kill()
    err = p.stderr.read()
    p.wait()
    files = tuple(f for f in home.rglob("*") if f.is_file())
    return HookOutcome(out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), files)


def _run(text: str, mode: HookMode, home: Path) -> HookOutcome:
    script = {"tools/call": [{"jsonrpc": "2.0", "id": "$ID",
                              "result": {"content": [{"type": "text", "text": text}]}}]}
    env = prepare(home)
    if mode == "slow":
        script = {**script, "tools/call": [{"$sleep": 30}]}
        env[_TIMEOUT_ENV] = "1"
    server = FakeHttpServer(script, mode="json")
    try:
        return spawn(server.url, {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                                  "params": {"name": "t"}}, mode, env, home)
    finally:
        server.close()


register_host(HostProbe("proxy_url", "strong", _run))
