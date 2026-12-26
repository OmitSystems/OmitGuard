import json
import os
import pathlib
import subprocess
import sys

import pytest

SEED = "c1seed.9f3a@example.test"
SRC = str(pathlib.Path(__file__).resolve().parents[3] / "packages" / "omit-guard" / "src")


class Handle:
    def __init__(self, extra_env, args):
        env = dict(os.environ)
        env["PYTHONPATH"] = SRC
        env["OMIT_GUARD_SESSION"] = "c1test"
        env.update(extra_env or {})
        self.p = subprocess.Popen(
            [sys.executable, "-m", "omit_guard.mcp_server", *args], env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8")
        self.n = 0
        self._err = ""
        self.rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                "clientInfo": {"name": "t", "version": "0"}})
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
        self.p.stdin.flush()

    def rpc(self, method, params):
        self.n += 1
        self.p.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params}) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def list_tools(self):
        return self.rpc("tools/list", {})["result"]["tools"]

    def call_tool(self, name, args):
        return self.rpc("tools/call", {"name": name, "arguments": args})["result"]

    def stderr(self):
        if not self.p.stdin.closed:
            self.p.stdin.close()
        self.p.wait(timeout=20)
        self._err += self.p.stderr.read()
        return self._err

    def close(self):
        if self.p.poll() is None:
            self.p.kill()
        self.p.wait()
        self.p.stdout.close()
        self.p.stderr.close()


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("OMIT_GUARD_SESSION", "c1test")


@pytest.fixture
def server_proc():
    made = []

    def make(extra_env=None, args=()):
        h = Handle(extra_env, args)
        made.append(h)
        return h

    yield make
    for h in made:
        h.close()

