import json
import os

import pytest

from omit_guard import proxy

from .conftest import SEED, msg

CALL = {"tools/call": [msg(id="$ID", result={"content": [{"type": "text", "text": f"a {SEED}"}]})]}


def call(p, i=5):
    p.send(msg(id=i, method="tools/call", params={"name": "t", "arguments": {}}))
    return p.recv()


@pytest.mark.parametrize("transport", ["stdio", "http"], indirect=True)
def test_call_result_redacted_end_to_end(proxy_proc, transport):
    p = proxy_proc(CALL, transport=transport)
    r = call(p)
    assert r["id"] == 5 and SEED not in json.dumps(r) and "<EMAIL_ADDRESS_1>" in json.dumps(r)
    assert SEED not in p.stderr()


def test_child_stderr_never_inherited(proxy_proc):
    p = proxy_proc({"tools/call": [{"$stderr": SEED}] + CALL["tools/call"]})
    call(p)
    p.proc.stdin.close()
    p.proc.wait(timeout=20)
    assert SEED not in p.stderr()


@pytest.mark.parametrize("transport", ["stdio", "http"], indirect=True)
def test_oversize_line_answered_not_fatal(proxy_proc, transport):
    small = msg(method="notifications/message", params={"level": "info", "data": "small"})
    p = proxy_proc({"tools/call": [{"$big": 1_500_000}, small]}, transport=transport)
    r = call(p, 9)
    assert r["id"] == 9 and r["result"]["isError"] is True
    assert r["result"]["content"][0]["text"] == "GUARD_OVERSIZE"
    assert p.recv()["params"]["data"] == "small"
    assert p.proc.poll() is None


def test_sdk_logging_silent(proxy_proc):
    p = proxy_proc(CALL)
    call(p)
    assert p.stderr() == ""


def test_session_key_ignores_host_env(monkeypatch):
    monkeypatch.delenv("OMIT_GUARD_SESSION", raising=False)
    a = proxy._session_key()
    monkeypatch.setenv("OMIT_GUARD_HOST", "a")
    assert proxy._session_key() == a
    monkeypatch.setenv("OMIT_GUARD_HOST", "b")
    assert proxy._session_key() == a
    monkeypatch.setenv("OMIT_GUARD_SESSION", "other")
    assert proxy._session_key() != a


def test_main_rejects_bad_args(monkeypatch):
    monkeypatch.delenv("OMIT_GUARD_HOST", raising=False)
    assert proxy.main(["--host", "hermes"]) == 2
    assert proxy.main(["--bogus", "--", "x"]) == 2
    assert "OMIT_GUARD_HOST" not in os.environ


def test_proxy_stdout_only_jsonrpc(proxy_proc):
    p = proxy_proc({"$start": [{"$stderr": "noise"}], **CALL})
    call(p)
    p.proc.stdin.close()
    lines = []
    while (line := p.recv_line()) is not None:
        lines.append(line)
    for line in lines:
        assert json.loads(line)["jsonrpc"] == "2.0"


def test_stderr_codes_only(proxy_proc):
    p = proxy_proc({"$start": [msg(method=SEED, params={})]})
    p.proc.stdin.close()
    p.proc.wait(timeout=20)
    lines = p.stderr().splitlines()
    assert lines and all(line.startswith("GUARD_") for line in lines)


def test_child_exit_closes_proxy_nonzero(proxy_proc):
    p = proxy_proc({"tools/call": [{"$exit": 3}]})
    p.send(msg(id=1, method="tools/call", params={"name": "t"}))
    assert p.proc.wait(timeout=20) == 3


def test_child_exit_zero_with_open_stdin_is_nonzero(proxy_proc):
    p = proxy_proc({"tools/call": [{"$exit": 0}]})
    p.send(msg(id=1, method="tools/call", params={"name": "t"}))
    assert p.proc.wait(timeout=20) != 0


def test_invalid_method_dropped_no_reply(proxy_proc):
    p = proxy_proc({"$start": [msg(id=1, method=SEED, params={})], **CALL})
    r = call(p)
    assert r["id"] == 5
    err = p.stderr()
    assert SEED not in err and "GUARD_BAD_ARGUMENT" in err


def test_roots_list_request_relayed(proxy_proc):
    p = proxy_proc({"$start": [msg(id="srv-1", method="roots/list")]})
    assert p.recv() == msg(id="srv-1", method="roots/list")


def alive_after(p):
    r = call(p, 77)
    assert r["id"] == 77 and SEED not in json.dumps(r)


def deep_script(n):
    return {"tools/call": [{"$raw": "[" * n}, *CALL["tools/call"]]}


def test_deep_nesting_5000_survives(proxy_proc):
    p = proxy_proc(deep_script(5000))
    alive_after(p)
    assert "Traceback" not in p.stderr() and p.proc.poll() is None


def test_deep_nesting_100000_survives(proxy_proc):
    p = proxy_proc(deep_script(100000))
    alive_after(p)
    assert "Traceback" not in p.stderr() and p.proc.poll() is None


def test_unsolicited_response_id_dropped(proxy_proc):
    p = proxy_proc({"$start": [msg(id="123-45-6789", result={})], **CALL})
    alive_after(p)
    assert "123-45-6789" not in p.stderr()


def test_batch_array_dropped_with_code(proxy_proc):
    p = proxy_proc({"tools/call": [{"$raw": json.dumps([msg(id=5, result={"content": [{"type": "text", "text": SEED}]})])},
                                     *CALL["tools/call"]]})
    r = call(p)
    assert SEED not in json.dumps(r)
    assert "GUARD_BAD_ARGUMENT" in p.stderr()


def test_non_json_child_stdout_dropped(proxy_proc):
    p = proxy_proc({"tools/call": [{"$raw": f"log line {SEED}"}, *CALL["tools/call"]]})
    r = call(p)
    assert r["id"] == 5 and SEED not in json.dumps(r) and SEED not in p.stderr()


def test_redactor_exception_withholds_through_run(proxy_proc):
    p = proxy_proc(CALL, extra_env={"P1_FAKE_RAISE": "1"})
    r = call(p)
    assert r["result"]["isError"] is True and r["result"]["content"][0]["text"] == "GUARD_DETECTOR_FAILED"
    assert SEED not in json.dumps(r) and SEED not in p.stderr()


import pytest


@pytest.mark.parametrize("n", [999_940, 1_000_000, 1_030_000])
def test_whole_line_oversize_boundary(proxy_proc, n):
    p = proxy_proc({"tools/call": [{"$big": n}]})
    r = call(p)
    assert r["result"]["content"][0]["text"] == "GUARD_OVERSIZE"


def test_oversize_prefix_does_not_pop_wrong_pending(proxy_proc):
    nested = {"$raw": '{"jsonrpc":"2.0","result":{"id":9},"pad":"' + "x" * 1_100_000 + '","id":9}'}
    p = proxy_proc({"tools/call": [nested, *CALL["tools/call"]]})
    r = call(p, 9)
    assert r["id"] == 9 and "<EMAIL_ADDRESS_1>" in json.dumps(r)
    assert "GUARD_OVERSIZE" in p.stderr()


def test_real_redactor_via_module_entry(proxy_proc):
    p = proxy_proc({"tools/call": [msg(id="$ID", result={"content": [{"type": "text", "text": f"a {SEED} 4111111111111111"}],
                                                      "n": 4111111111111111})]}, real=True)
    r = call(p)
    out = json.dumps(r)
    assert SEED not in out and "4111111111111111" not in out and "<EMAIL_ADDRESS_1>" in out
    assert p.stderr() == ""


def test_call_result_note_once_end_to_end(proxy_proc):
    from omit_guard.placeholders import NOTE
    p = proxy_proc(CALL)
    assert NOTE in call(p)["result"]["content"][0]["text"]
    assert NOTE not in call(p, 6)["result"]["content"][0]["text"]
