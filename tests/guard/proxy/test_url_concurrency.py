import asyncio
import io
import json
import time

import httpx

from omit_guard import upstream_http
from omit_guard.proxy import run_url


def msg(**kw):
    return {"jsonrpc": "2.0", **kw}


def call(rid, method="tools/call"):
    return msg(id=rid, method=method, params={"name": "t"})


def ok(text="done"):
    return msg(id="$ID", result={"content": [{"type": "text", "text": text}]})


def relay(server, *messages, timeout=5, headers=()):
    stdin = io.BytesIO("".join(json.dumps(m) + "\n" for m in messages).encode())
    stdout = io.BytesIO()
    asyncio.run(asyncio.wait_for(run_url(server.url, headers_env=headers, session_key="p1test", stdin=stdin,
                                         stdout=stdout, call_timeout_s=timeout), 30))
    return [json.loads(line) for line in stdout.getvalue().splitlines()]


def until(ready, limit=5):
    end = time.monotonic() + limit
    while not ready() and time.monotonic() < end:
        time.sleep(0.01)
    return ready()


class Stdin:
    """Lines of messages; a callable step holds the next line back until it returns true."""

    def __init__(self, *steps):
        self.steps = list(steps)

    def readline(self):
        while self.steps:
            step = self.steps.pop(0)
            if not callable(step):
                return (json.dumps(step) + "\n").encode()
            assert until(step)
        return b""


def methods(server):
    return [r["json"].get("method") for r in server.requests]


def test_slow_call_does_not_block_a_fast_one(fake_http_server):
    server = fake_http_server({"tools/call": [{"$sleep": 1.5}, ok()], "tools/list": [msg(id="$ID", result={"tools": []})]})
    out = relay(server, call(1), call(2, "tools/list"))
    assert [m["id"] for m in out] == [2, 1]


def test_sampling_inside_a_tool_call_is_refused_and_the_call_completes(fake_http_server, monkeypatch):
    monkeypatch.setattr(upstream_http, "MAX_IN_FLIGHT", 1, raising=False)
    ask = msg(id=2, method="sampling/createMessage", params={})
    server = fake_http_server({"tools/call": [ask, {"$await_reply": 2}, ok()]}, mode="sse")
    out = relay(server, call(2), timeout=3)
    assert out == [ok() | {"id": 2}]
    refusals = [r["json"] for r in server.requests if "method" not in r["json"]]
    assert [r["error"]["code"] for r in refusals] == [-32601]


def test_call_timed_out_before_it_was_sent_never_reaches_the_server(fake_http_server):
    hello = msg(id="$ID", result={"protocolVersion": "2025-06-18", "capabilities": {}})
    keepalive = {"$raw_chunks": [": k\n\n"] * 6}
    server = fake_http_server({"initialize": [keepalive, hello]}, mode="sse", chunk_delay=0.2)
    out = relay(server, msg(id=1, method="initialize", params={}), call(2), timeout=0.5)
    assert "tools/call" not in methods(server)
    assert {m["id"] for m in out} == {1, 2}
    assert next(m for m in out if m["id"] == 2)["result"]["content"][0]["text"] == "GUARD_TIMEOUT"


def test_call_cancelled_while_queued_is_never_sent(fake_http_server, monkeypatch):
    monkeypatch.setattr(upstream_http, "MAX_IN_FLIGHT", 1, raising=False)
    server = fake_http_server({"tools/call": [{"$sleep": 0.5}, ok()], "tools/list": [msg(id="$ID", result={"tools": []})]})
    cancel = msg(method="notifications/cancelled", params={"requestId": 2})
    out = relay(server, call(1), call(2, "tools/list"), cancel)
    assert [m["id"] for m in out] == [1]
    assert "tools/list" not in methods(server)


def test_requests_in_flight_are_bounded(fake_http_server, monkeypatch):
    monkeypatch.setattr(upstream_http, "MAX_IN_FLIGHT", 1, raising=False)
    server = fake_http_server({"tools/call": [{"$sleep": 0.3}, ok()], "tools/list": [msg(id="$ID", result={"tools": []})]})
    out = relay(server, call(1), call(2, "tools/list"))
    assert [m["id"] for m in out] == [1, 2]


def test_requests_wait_for_initialize_and_carry_its_session_id(fake_http_server):
    hello = msg(id="$ID", result={"protocolVersion": "2025-06-18", "capabilities": {}})
    server = fake_http_server({"initialize": [{"$sleep": 0.3}, hello], "tools/call": [ok()]}, session_id="session-one")
    relay(server, msg(id=1, method="initialize", params={}), msg(method="notifications/initialized"), call(2))
    assert methods(server) == ["initialize", "notifications/initialized", "tools/call"]
    assert all(r["headers"].get("Mcp-Session-Id") == "session-one" for r in server.requests[1:])


def test_non_ascii_header_value_gets_a_fixed_error_without_the_value(fake_http_server, monkeypatch, capsys):
    server = fake_http_server({})
    monkeypatch.setenv("TEST_AUTH", "s\u00e9cret-value")
    out = relay(server, msg(id=1, method="initialize", params={}), headers=(("Authorization", "TEST_AUTH"),))
    assert out == [msg(id=1, error={"code": -32603, "message": "GUARD_SOURCE_UNREADABLE"})]
    assert "cret-value" not in capsys.readouterr().err and server.requests == []


def test_indented_json_reply_is_read_whole(fake_http_server):
    body = json.dumps(msg(id=1, result={"content": [{"type": "text", "text": "done"}]}), indent=2)
    server = fake_http_server({"tools/call": [{"$raw": body}]})
    assert relay(server, call(1)) == [msg(id=1, result={"content": [{"type": "text", "text": "done"}]})]


def test_expired_session_ends_the_proxy_while_another_call_streams(fake_http_server):
    hello = msg(id="$ID", result={"protocolVersion": "2025-06-18", "capabilities": {}})
    server = fake_http_server({"initialize": [hello], "tools/call": [{"$endless": True}]}, mode="sse",
                              session_id="session-one", expire_on={"tools/list"})
    stdin = Stdin(msg(id=1, method="initialize", params={}), call(2), lambda: "tools/call" in methods(server),
                  call(3, "tools/list"))

    async def timed():
        return await asyncio.wait_for(run_url(server.url, headers_env=(), session_key="p1test", stdin=stdin,
                                              stdout=io.BytesIO(), call_timeout_s=20), 5)

    assert asyncio.run(timed()) != 0


def test_cancelled_call_without_headers_frees_its_slot(monkeypatch):
    monkeypatch.setattr(upstream_http, "MAX_IN_FLIGHT", 1, raising=False)

    async def slow(request):
        if b"tools/call" in request.content:
            seen.append(1)
            await asyncio.sleep(4)
        return httpx.Response(200, json=msg(id=2, result={"tools": []}))

    seen = []
    real = httpx.AsyncClient
    monkeypatch.setattr(upstream_http.httpx, "AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(slow)))
    stdin = Stdin(call(1), lambda: seen, msg(method="notifications/cancelled", params={"requestId": 1}),
                  call(2, "tools/list"))
    stdout = io.BytesIO()
    started = time.monotonic()
    asyncio.run(run_url("http://127.0.0.1:9/mcp", headers_env=(), session_key="p1test", stdin=stdin, stdout=stdout,
                        call_timeout_s=10))
    assert time.monotonic() - started < 3
    assert [json.loads(line)["id"] for line in stdout.getvalue().splitlines()] == [2]
