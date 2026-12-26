import asyncio
import io
import json
import time

from omit_guard.proxy import run_url

from .test_url_concurrency import Stdin, until


def msg(**kw):
    return {"jsonrpc": "2.0", **kw}


def caps_msg():
    return msg(id=1, method="initialize", params={"capabilities": {"sampling": {}, "elicitation": {}, "tasks": {}}})


def one_request(method="tools/call", rid=1):
    return io.BytesIO((json.dumps(msg(id=rid, method=method, params={"name": "t"})) + "\n").encode())


def test_sse_event_over_cap_before_blank_line_gets_fixed_error(fake_http_server):
    server = fake_http_server({"tools/call": [{"$sse_no_blank": "x" * 1_100_000}]}, mode="sse")
    stdout = io.BytesIO()
    assert asyncio.run(run_url(server.url, headers_env=(), session_key="p1test", stdin=one_request(), stdout=stdout, call_timeout_s=1)) == 0
    reply = json.loads(stdout.getvalue())
    assert reply["result"]["content"][0]["text"] == "GUARD_OVERSIZE"
    assert len(stdout.getvalue()) < 1000


def test_slow_loris_cannot_exceed_call_timeout(fake_http_server):
    server = fake_http_server({"tools/call": [{"$raw_chunks": ["data: {", "\"jsonrpc\":\"2.0\""]}]}, mode="sse", chunk_delay=0.5)
    stdout = io.BytesIO()
    started = time.monotonic()
    assert asyncio.run(run_url(server.url, headers_env=(), session_key="p1test", stdin=one_request(), stdout=stdout, call_timeout_s=0.2)) == 0
    assert time.monotonic() - started < 1.5
    assert json.loads(stdout.getvalue())["result"]["content"][0]["text"] == "GUARD_TIMEOUT"


def test_redirect_is_not_followed_and_location_is_not_logged(fake_http_server, capsys):
    server = fake_http_server({}, status=302, redirect_url="https://secret-location.test/mcp")
    stdout = io.BytesIO()
    assert asyncio.run(run_url(server.url, headers_env=(), session_key="p1test", stdin=one_request(), stdout=stdout)) == 0
    assert json.loads(stdout.getvalue())["result"]["content"][0]["text"] == "GUARD_SOURCE_UNREADABLE"
    assert server.followups == 0 and "secret-location" not in capsys.readouterr().err + stdout.getvalue().decode()


def test_session_404_exits_nonzero_without_new_initialize(fake_http_server):
    server = fake_http_server({"initialize": [msg(id="$ID", result={"protocolVersion": "2025-06-18", "capabilities": {}})]}, session_id="session-one", expire_on={"tools/call"})
    stdin = io.BytesIO((json.dumps(caps_msg()) + "\n" + json.dumps(msg(id=2, method="tools/call", params={"name": "t"})) + "\n").encode())
    assert asyncio.run(run_url(server.url, headers_env=(), session_key="p1test", stdin=stdin, stdout=io.BytesIO())) != 0
    assert [r["json"].get("method") for r in server.requests].count("initialize") == 1


def test_timeout_closes_http_response(fake_http_server):
    server = fake_http_server({"tools/call": [{"$sleep": 2}]})
    assert asyncio.run(run_url(server.url, headers_env=(), session_key="p1test", stdin=one_request(), stdout=io.BytesIO(), call_timeout_s=0.5)) == 0
    assert until(lambda: server.disconnects >= 1)


def test_host_cancel_closes_http_response(fake_http_server):
    server = fake_http_server({"tools/call": [{"$sleep": 2}]})
    stdin = Stdin(msg(id=1, method="tools/call", params={"name": "t"}), lambda: server.requests,
                  msg(method="notifications/cancelled", params={"requestId": 1}))
    stdout = io.BytesIO()
    assert asyncio.run(run_url(server.url, headers_env=(), session_key="p1test", stdin=stdin, stdout=stdout, call_timeout_s=5)) == 0
    assert until(lambda: server.disconnects >= 1) and stdout.getvalue() == b""


def test_json_body_is_capped_before_full_buffering(fake_http_server):
    server = fake_http_server({"tools/call": [{"$big": 5000}]})
    stdout = io.BytesIO()
    assert asyncio.run(run_url(server.url, headers_env=(), session_key="p1test", stdin=one_request(), stdout=stdout, max_result_bytes=1000, call_timeout_s=1)) == 0
    assert json.loads(stdout.getvalue())["result"]["content"][0]["text"] == "GUARD_OVERSIZE"


def test_initialize_failure_is_fatal_and_never_opens_get(fake_http_server):
    server = fake_http_server({}, status=401)
    stdout = io.BytesIO()
    stdin = io.BytesIO((json.dumps(caps_msg()) + "\n").encode())
    assert asyncio.run(run_url(server.url, headers_env=(), session_key="p1test", stdin=stdin, stdout=stdout)) != 0
    assert json.loads(stdout.getvalue())["error"]["message"] == "GUARD_SOURCE_UNREADABLE"
    assert len(server.requests) == 1 and server.get_requests == []


def test_url_unsolicited_response_id_dropped(fake_http_server):
    server = fake_http_server({"tools/call": [msg(id="123-45-6789", result={}), msg(id="$ID", result={"content": []})]}, mode="sse")
    stdout = io.BytesIO()
    assert asyncio.run(run_url(server.url, headers_env=(), session_key="p1test", stdin=one_request(), stdout=stdout, call_timeout_s=2)) == 0
    lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert [m.get("id") for m in lines] == [1]
    assert "123-45-6789" not in stdout.getvalue().decode()


def test_endless_stream_is_cut_by_timeout(fake_http_server):
    server = fake_http_server({"tools/call": [{"$endless": True}]}, mode="sse")
    stdout = io.BytesIO()
    assert asyncio.run(run_url(server.url, headers_env=(), session_key="p1test", stdin=one_request(), stdout=stdout, call_timeout_s=0.3)) == 0
    assert json.loads(stdout.getvalue())["result"]["content"][0]["text"] == "GUARD_TIMEOUT"
