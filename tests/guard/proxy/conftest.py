import json
import os
import pathlib
import queue
import subprocess
import sys
import threading
import time

import pytest

from omit_guard import api

from .fake_server import fake_redactor

ROOT = pathlib.Path(__file__).resolve().parents[3]
SRC = ROOT / "packages" / "omit-guard" / "src"
FAKE_SERVER = pathlib.Path(__file__).with_name("fake_server.py")
SEED = "p1seed.4c2e@example.test"

_LAUNCH = (
    "import sys; from omit_guard import api; "
    "from tests.guard.proxy.fake_server import fake_redactor; "
    "api.set_redactor(fake_redactor); "
    "from omit_guard import names, proxy; import os; names.preload = lambda: None; rc = proxy.main(sys.argv[1:]); sys.stdout.flush(); os._exit(rc)"
)


def msg(**kw):
    return {"jsonrpc": "2.0", **kw}


@pytest.fixture(autouse=True)
def env(monkeypatch, guard_env):
    monkeypatch.setenv("OMIT_GUARD_SESSION", "p1test")
    api.set_redactor(fake_redactor)
    yield
    api.set_redactor(None)


class ProxyProc:
    def __init__(self, proc, record=None):
        self.proc = proc
        self.record = record
        self._out: queue.Queue = queue.Queue()
        self._err = bytearray()
        threading.Thread(target=self._pump_out, daemon=True).start()
        threading.Thread(target=self._pump_err, daemon=True).start()

    def _pump_out(self):
        for line in self.proc.stdout:
            self._out.put(line)
        self._out.put(None)

    def _pump_err(self):
        for chunk in iter(lambda: self.proc.stderr.read(1), b""):
            self._err += chunk

    def send(self, m):
        self.proc.stdin.write((json.dumps(m) + "\n").encode())
        self.proc.stdin.flush()

    def recv(self, timeout=20):
        line = self._out.get(timeout=timeout)
        return None if line is None else json.loads(line)

    def recv_line(self, timeout=20):
        return self._out.get(timeout=timeout)

    def recv_all(self, timeout=1.0):
        out = []
        while True:
            try:
                line = self._out.get(timeout=timeout)
            except queue.Empty:
                return out
            if line is None:
                return out
            out.append(json.loads(line))

    def child_received(self, wait=0.0):
        time.sleep(wait)
        path = self.record
        if path is None or not os.path.exists(path):
            return []
        out = []
        for line in open(path, encoding="utf-8"):
            try:
                out.append(json.loads(line))
            except (ValueError, RecursionError):
                out.append(None)
        return out

    def wait_child(self, n, timeout=10):
        end = time.time() + timeout
        while time.time() < end:
            got = self.child_received()
            if len(got) >= n:
                return got
            time.sleep(0.05)
        return self.child_received()

    def stderr(self):
        return bytes(self._err).decode(errors="replace")


@pytest.fixture
def transport(request):
    return request.param


@pytest.fixture
def proxy_proc(tmp_path, monkeypatch, fake_http_server):
    procs = []

    def start(script, host=None, session=True, extra_env=None, real=False, record=False, cmd=None,
              transport="stdio"):
        rec = str(tmp_path / "child_stdin.log") if record else None
        if rec:
            script = {**script, "$record": rec}
        env = dict(os.environ)
        env["PYTHONPATH"] = os.pathsep.join([str(SRC), str(ROOT)])
        env["OMIT_DATA_DIR"] = os.environ["OMIT_DATA_DIR"]
        if not session:
            env.pop("OMIT_GUARD_SESSION", None)
        env.update(extra_env or {})
        launch = ["-m", "omit_guard.proxy"] if real else ["-c", _LAUNCH]
        if transport == "http":
            server = fake_http_server(script, mode="sse")
            args = ["--host", host or "generic", "--url", server.url]
            full = [sys.executable, *launch, *args]
        else:
            path = tmp_path / "script.json"
            path.write_text(json.dumps(script))
            args = ["--host", host or "generic"]
            child = cmd or [sys.executable, str(FAKE_SERVER), str(path)]
            full = [sys.executable, *launch, *args, "--", *child]
        p = subprocess.Popen(full, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, env=env, cwd=str(ROOT))
        procs.append(p)
        return ProxyProc(p, rec)

    yield start
    for p in procs:
        p.kill()
        p.wait()


@pytest.fixture
def fake_http_server():
    from .fake_http_server import FakeHttpServer
    made = []

    def make(script, **kw):
        s = FakeHttpServer(script, **kw)
        made.append(s)
        return s

    yield make
    for s in made:
        s.close()
