import json
import os
import subprocess
import sys

import pytest

from .conftest import FAKE_SERVER, ROOT, SEED, SRC, msg

CALL = {"tools/call": [msg(id="$ID", result={"content": [{"type": "text", "text": f"a {SEED}"}]})]}
PRE = '{"jsonrpc":"2.0","id":5,"result":'


def test_timeout_env_override(monkeypatch):
    from omit_guard.proxy import call_timeout_s
    monkeypatch.setenv("OMIT_GUARD_PROXY_TIMEOUT", "7.5")
    assert call_timeout_s() == 7.5
    for bad in ("0", "-3", "nan", "x"):
        monkeypatch.setenv("OMIT_GUARD_PROXY_TIMEOUT", bad)
        assert call_timeout_s() == 120.0
    monkeypatch.delenv("OMIT_GUARD_PROXY_TIMEOUT")
    assert call_timeout_s() == 120.0


@pytest.mark.parametrize("transport", ["stdio", "http"], indirect=True)
def test_timeout_replies_to_host_and_cancels_child(proxy_proc, transport):
    p = proxy_proc({"tools/call": [{"$sleep": 3}]}, extra_env={"OMIT_GUARD_PROXY_TIMEOUT": "0.5"}, record=True, transport=transport)
    p.send(msg(id=4, method="tools/call", params={"name": "t"}))
    r = p.recv()
    assert r["id"] == 4 and r["result"]["isError"] and r["result"]["content"][0]["text"] == "GUARD_TIMEOUT"
    got = p.wait_child(2)
    assert got[1]["method"] == "notifications/cancelled" and got[1]["params"]["requestId"] == 4


@pytest.mark.parametrize("transport", ["stdio", "http"], indirect=True)
def test_late_response_after_timeout_dropped(proxy_proc, transport):
    script = {"tools/call": [{"$sleep": 1.2}, msg(id="$ID", result={"content": [{"type": "text", "text": SEED}]})]}
    p = proxy_proc(script, extra_env={"OMIT_GUARD_PROXY_TIMEOUT": "0.3"}, transport=transport)
    p.send(msg(id=4, method="tools/call", params={"name": "t"}))
    assert p.recv()["result"]["content"][0]["text"] == "GUARD_TIMEOUT"
    assert p.recv_all(timeout=2.5) == [] and SEED not in p.stderr()


def test_response_inside_timeout_not_replaced(proxy_proc):
    p = proxy_proc(CALL, extra_env={"OMIT_GUARD_PROXY_TIMEOUT": "5"})
    p.send(msg(id=4, method="tools/call", params={"name": "t"}))
    assert "<EMAIL_ADDRESS_1>" in json.dumps(p.recv())
    assert p.recv_all(timeout=1.0) == []


def test_cancelled_and_concurrent_ids_forwarded_unchanged(proxy_proc):
    p = proxy_proc({}, record=True)
    p.send(msg(id=1, method="tools/call", params={"name": "t"}))
    p.send(msg(id=2, method="tools/call", params={"name": "t"}))
    p.send(msg(method="notifications/cancelled", params={"requestId": 1}))
    rec = p.wait_child(3)
    assert [m.get("id") for m in rec[:2]] == [1, 2]
    assert rec[2] == msg(method="notifications/cancelled", params={"requestId": 1})


@pytest.mark.parametrize("transport", ["stdio", "http"], indirect=True)
def test_host_cancel_stops_the_timeout_reply(proxy_proc, transport):
    p = proxy_proc({"tools/call": [{"$sleep": 1.5}]}, extra_env={"OMIT_GUARD_PROXY_TIMEOUT": "0.4"}, transport=transport)
    p.send(msg(id=1, method="tools/call", params={"name": "t"}))
    p.send(msg(method="notifications/cancelled", params={"requestId": 1}))
    assert p.recv_all(timeout=2.0) == []


def test_progress_arrives_before_its_response(proxy_proc):
    msgs = [msg(method="notifications/progress", params={"progressToken": 1, "progress": i, "message": f"p{i} {SEED}"})
            for i in range(20)]
    p = proxy_proc({"tools/call": msgs + [msg(id="$ID", result={"content": [{"type": "text", "text": SEED}]})]})
    p.send(msg(id=1, method="tools/call", params={"name": "t"}))
    got = [p.recv() for _ in range(21)]
    assert got[-1].get("id") == 1 and all(g.get("method") == "notifications/progress" for g in got[:-1])
    assert SEED not in json.dumps(got)


def test_deep_host_line_then_ping_survives(proxy_proc):
    p = proxy_proc({"ping": [msg(id="$ID", result={})]}, record=True)
    p.proc.stdin.write(b"[" * 5000 + b"\n")
    p.proc.stdin.flush()
    p.send(msg(id=7, method="ping"))
    assert p.recv() == msg(id=7, result={})
    assert p.proc.poll() is None


def test_server_request_id_changed_by_redactor_refused(proxy_proc):
    p = proxy_proc({"$start": [msg(id="123456789012", method="roots/list")], **CALL})
    p.send(msg(id=5, method="tools/call", params={"name": "t"}))
    seen = p.recv_all(timeout=1.5)
    assert all(m.get("method") != "roots/list" for m in seen)
    assert "GUARD_BAD_ARGUMENT" in p.stderr()


def test_dropped_server_request_gets_error_reply(proxy_proc):
    p = proxy_proc({"$start": [msg(id="srv-9", method=SEED, params={})], **CALL}, record=True)
    p.send(msg(id=5, method="tools/call", params={"name": "t"}))
    assert p.recv()["id"] == 5
    reply = p.wait_child(2)[1]
    assert reply["id"] == "srv-9" and reply["error"]["code"] == -32601
    assert SEED not in json.dumps(reply) and SEED not in p.stderr()


def test_server_request_id_over_36_chars_dropped_without_reply(proxy_proc):
    long_id = "a" * 37
    p = proxy_proc({"$start": [msg(id=long_id, method="roots/list")], **CALL}, record=True)
    p.send(msg(id=5, method="tools/call", params={"name": "t"}))
    seen = p.recv_all(timeout=1.5)
    assert all(m.get("method") != "roots/list" for m in seen)
    assert all(m.get("id") != long_id for m in p.child_received())


def test_batch_of_server_requests_each_answered_and_logged(proxy_proc):
    batch = json.dumps([msg(id="b-1", method="roots/list"), msg(id="b-2", method="sampling/createMessage"),
                        msg(method="notifications/message", params={"data": SEED})])
    p = proxy_proc({"$start": [{"$raw": batch}], **CALL}, record=True)
    p.send(msg(id=5, method="tools/call", params={"name": "t"}))
    seen = p.recv_all(timeout=1.5)
    assert SEED not in json.dumps(seen) and SEED not in p.stderr()
    replies = [m for m in p.wait_child(3) if m and "error" in m]
    assert sorted(m["id"] for m in replies) == ["b-1", "b-2"]
    assert "GUARD_BAD_ARGUMENT" in p.stderr()


@pytest.mark.parametrize("item", [
    {"$raw": PRE + "[" * 5000},
    {"$raw": PRE + "{not json"},
    {"$rawbytes": PRE + "\\xff\\xfe}"},
    {"$raw": PRE + "NaN}"},
])
def test_dropped_response_to_pending_id_gets_error_reply(proxy_proc, item):
    p = proxy_proc({"tools/call": [item]})
    p.send(msg(id=5, method="tools/call", params={"name": "t"}))
    r = p.recv()
    assert r["id"] == 5 and r["result"]["isError"] is True
    assert r["result"]["content"][0]["text"].startswith("GUARD_")


def test_invalid_utf8_line_logged_with_code(proxy_proc):
    p = proxy_proc({"$start": [{"$rawbytes": "\\xff\\xfe junk"}], **CALL})
    p.send(msg(id=5, method="tools/call", params={"name": "t"}))
    assert p.recv()["id"] == 5
    assert "GUARD_BAD_ARGUMENT" in p.stderr()


def test_main_exits_promptly_despite_nondaemon_thread():
    code = (
        "import sys, threading, time\n"
        "from omit_guard import proxy\n"
        "async def fake_run(*a, **k):\n"
        "    threading.Thread(target=time.sleep, args=(30,)).start()\n"
        "    return 5\n"
        "proxy.run = fake_run\n"
        "sys.exit(proxy.main(['--host', 'generic', '--', 'x']))\n"
    )
    env = dict(os.environ, PYTHONPATH=os.pathsep.join([str(SRC), str(ROOT)]))
    r = subprocess.run([sys.executable, "-c", code], env=env, timeout=10, capture_output=True)
    assert r.returncode == 5


def _shim(tmp_path, target_args):
    if os.name == "nt":
        shim = tmp_path / "p2srv.cmd"
        shim.write_text(f'@"{sys.executable}" {target_args}\r\n')
    else:
        shim = tmp_path / "p2srv"
        shim.write_text(f'#!/bin/sh\nexec "{sys.executable}" {target_args}\n')
        shim.chmod(0o755)
    return shim


def test_resolve_cmd_uses_which(tmp_path, monkeypatch):
    from omit_guard.proxy import resolve_cmd
    shim = _shim(tmp_path, "x")
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    out = resolve_cmd(["p2srv", "--x"])
    assert out[1:] == ["--x"] and os.path.samefile(out[0], shim)
    from omit_guard.errors import GuardError
    with pytest.raises(GuardError) as e:
        resolve_cmd(["definitely-not-a-command-zz"])
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"


def test_path_resolved_command_launches_end_to_end(proxy_proc, tmp_path):
    script = tmp_path / "s.json"
    script.write_text(json.dumps(CALL))
    _shim(tmp_path, f'"{FAKE_SERVER}" "{script}"')
    p = proxy_proc({}, real=True, cmd=["p2srv"],
                   extra_env={"PATH": str(tmp_path) + os.pathsep + os.environ["PATH"]})
    p.send(msg(id=5, method="tools/call", params={"name": "t"}))
    r = p.recv()
    assert r["id"] == 5 and SEED not in json.dumps(r)


@pytest.mark.parametrize("method", [[], {}, 5, None])
def test_server_non_string_method_does_not_kill_proxy(proxy_proc, method):
    p = proxy_proc({"$start": [msg(id="srv-1", method=method)], **CALL}, record=True)
    p.send(msg(id=5, method="tools/call", params={"name": "t"}))
    assert p.recv()["id"] == 5
    assert p.proc.poll() is None


@pytest.mark.parametrize("method", [[], {}, 5])
def test_host_non_string_method_does_not_kill_proxy(proxy_proc, method):
    p = proxy_proc({"ping": [msg(id="$ID", result={})]}, record=True)
    p.send(msg(id=3, method=method))
    p.send(msg(id=7, method="ping"))
    assert p.recv() == msg(id=7, result={})


def test_cancelled_requests_release_pending(proxy_proc):
    p = proxy_proc({"ping": [msg(id="$ID", result={})]})
    blob = b"".join(
        json.dumps(msg(id=i, method="tools/call", params={"name": "t"})).encode() + b"\n"
        + json.dumps(msg(method="notifications/cancelled", params={"requestId": i})).encode() + b"\n"
        for i in range(10050)
    )
    p.proc.stdin.write(blob)
    p.proc.stdin.flush()
    p.send(msg(id=99999, method="ping"))
    assert p.recv(timeout=60) == msg(id=99999, result={})


def test_resolve_cmd_ignores_cwd_planted_shim(tmp_path, monkeypatch):
    from omit_guard.proxy import resolve_cmd
    cwd, real = tmp_path / "cwd", tmp_path / "real"
    cwd.mkdir()
    real.mkdir()
    ext = ".cmd" if os.name == "nt" else ""
    for d in (cwd, real):
        f = d / f"p2npx{ext}"
        f.write_text("x")
        f.chmod(0o755)
    monkeypatch.chdir(cwd)
    monkeypatch.setenv("PATH", os.pathsep.join(["", ".", str(real)]))
    assert os.path.samefile(resolve_cmd(["p2npx"])[0], real / f"p2npx{ext}")
    monkeypatch.setenv("PATH", os.pathsep.join(["", "."]))
    from omit_guard.errors import GuardError
    with pytest.raises(GuardError) as e:
        resolve_cmd(["p2npx"])
    assert e.value.code == "GUARD_SOURCE_UNREADABLE"


@pytest.mark.skipif(os.name != "nt", reason="cmd shims are Windows only")
@pytest.mark.parametrize("arg", ['a" & echo X & "', "a|b", "a%PATH%", "a^b", "a<b", "a\nb"])
def test_cmd_shim_refuses_shell_metacharacters(tmp_path, monkeypatch, arg):
    from omit_guard.proxy import resolve_cmd
    (tmp_path / "p2m.cmd").write_text("@echo off\r\n")
    monkeypatch.setenv("PATH", str(tmp_path))
    from omit_guard.errors import GuardError
    with pytest.raises(GuardError) as e:
        resolve_cmd(["p2m", arg])
    assert e.value.code == "GUARD_BAD_ARGUMENT"
    assert resolve_cmd(["p2m", "plain-arg_1.json"])[1:] == ["plain-arg_1.json"]


def test_batch_replies_capped_at_100(proxy_proc):
    batch = json.dumps([msg(id=f"b-{i}", method="roots/list") for i in range(150)])
    p = proxy_proc({"$start": [{"$raw": batch}], **CALL}, record=True)
    p.send(msg(id=5, method="tools/call", params={"name": "t"}))
    assert p.recv()["id"] == 5
    p.recv_all(timeout=1.0)
    assert len([m for m in p.child_received() if m and "error" in m]) == 100


def test_timer_firing_during_slow_scrub_drops_late_response(proxy_proc):
    p = proxy_proc(CALL, extra_env={"OMIT_GUARD_PROXY_TIMEOUT": "0.3", "P2_FAKE_SLEEP": "1.2"})
    p.send(msg(id=4, method="tools/call", params={"name": "t"}))
    assert p.recv()["result"]["content"][0]["text"] == "GUARD_TIMEOUT"
    assert p.recv_all(timeout=2.5) == []


def test_hung_initialize_is_not_timed_out(proxy_proc):
    init = msg(id="$ID", result={"protocolVersion": "2025-06-18", "capabilities": {}})
    p = proxy_proc({"initialize": [{"$sleep": 1.0}, init]}, extra_env={"OMIT_GUARD_PROXY_TIMEOUT": "0.3"})
    p.send(msg(id=1, method="initialize", params={"capabilities": {}}))
    r = p.recv()
    assert r["id"] == 1 and "result" in r
