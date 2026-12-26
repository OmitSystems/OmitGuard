import json
import os
import subprocess
import sys
import sysconfig
from pathlib import Path
from types import SimpleNamespace

from tests.guard.leak.registry import probe_env

from .conftest import FAKE_SERVER, SEED, msg

CALL = {"tools/call": [msg(id="$ID", result={"content": [{"type": "text", "text": f"a {SEED}"}]})]}


def proxy_env_for_launch(tmp_path):
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "names.json").write_text('{"enabled": false}')
    env = probe_env(data)
    env["OMIT_GUARD_SESSION"] = "c1launch"
    return env


def run_jsonrpc(argv, message, env):
    p = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, env=env)
    try:
        out, err = p.communicate((json.dumps(message) + "\n").encode(), timeout=60)
    finally:
        p.kill()
    return SimpleNamespace(stdout=out.decode("utf-8", "replace"), stderr=err.decode("utf-8", "replace"))


def test_installed_console_script_and_written_module_form_both_scrub(tmp_path):
    script = tmp_path / "script.json"
    script.write_text(json.dumps(CALL), encoding="utf-8")
    env = proxy_env_for_launch(tmp_path)
    console = Path(sysconfig.get_path("scripts")) / ("omit-guard.exe" if os.name == "nt" else "omit-guard")
    assert console.exists()
    forms = [[str(console), "proxy", "--host", "generic", "--", sys.executable, str(FAKE_SERVER), str(script)], [sys.executable, "-m", "omit_guard.proxy", "--host", "generic", "--", sys.executable, str(FAKE_SERVER), str(script)]]
    for argv in forms:
        result = run_jsonrpc(argv, msg(id=5, method="tools/call", params={"name": "t"}), env)
        assert SEED not in result.stdout + result.stderr and "<EMAIL_ADDRESS_1>" in result.stdout
