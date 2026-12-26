import json
import os
import pathlib
import queue
import subprocess
import sys
import threading

import pytest

from omit_guard import names

SRC = pathlib.Path(names.__file__).resolve().parents[1]
FAKE = pathlib.Path(__file__).with_name("fake_server.py")
INIT = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
REDACT = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
          "params": {"name": "guard_redact", "arguments": {"text": "hello"}}}


def _unloadable_model(data):
    root = data / "models" / f"{names.MODEL_NAME}-{names.MODEL_VERSION}" / names.MODEL_NAME
    (root / f"{names.MODEL_NAME}-{names.MODEL_VERSION}").mkdir(parents=True)
    (root / "meta.json").write_text(json.dumps({"version": names.MODEL_VERSION}), encoding="utf-8")


@pytest.fixture
def talk(tmp_path):
    procs = []

    def start(*argv):
        env = dict(os.environ, OMIT_DATA_DIR=str(tmp_path), PYTHONPATH=str(SRC))
        p = subprocess.Popen([sys.executable, "-m", *argv], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, env=env, cwd=tmp_path)
        procs.append(p)
        lines = queue.Queue()
        threading.Thread(target=lambda: [lines.put(x) for x in p.stdout], daemon=True).start()

        def send(msg, reply=True):
            p.stdin.write(json.dumps(msg).encode() + b"\n")
            p.stdin.flush()
            return json.loads(lines.get(timeout=15)) if reply else None
        return send
    yield start
    for p in procs:
        p.stdin.close()
        p.kill()
        p.wait()


def test_proxy_answers_first_message_while_stdin_stays_open(talk, tmp_path):
    (tmp_path / "names.json").write_text('{"enabled": true}', encoding="utf-8")
    _unloadable_model(tmp_path)
    script = tmp_path / "script.json"
    script.write_text(json.dumps({"initialize": [{"jsonrpc": "2.0", "id": "$ID", "result": {
        "protocolVersion": "2025-06-18", "capabilities": {}, "serverInfo": {"name": "f", "version": "1"}}}]}),
        encoding="utf-8")
    send = talk("omit_guard.proxy", "--host", "claude-code", "--", sys.executable, str(FAKE), str(script))
    assert send(INIT)["id"] == 1


@pytest.mark.parametrize("enabled_at_start", [True, False])
def test_server_answers_when_the_model_arrives_after_start(talk, tmp_path, enabled_at_start):
    (tmp_path / "names.json").write_text(json.dumps({"enabled": enabled_at_start}), encoding="utf-8")
    send = talk("omit_guard.mcp_server")
    assert send(INIT)["id"] == 1
    send({"jsonrpc": "2.0", "method": "notifications/initialized"}, reply=False)
    (tmp_path / "names.json").write_text('{"enabled": true}', encoding="utf-8")
    _unloadable_model(tmp_path)
    reply = send(REDACT)
    assert reply["id"] == 2 and "GUARD_NAMES_MODEL_MISSING" in json.dumps(reply)
