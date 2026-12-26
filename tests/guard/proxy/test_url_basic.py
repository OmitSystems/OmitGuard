import asyncio
import io
import json

from omit_guard import proxy
from omit_guard.proxy import run_url

SEED = "p1seed.4c2e@example.test"


def msg(**kw):
    return {"jsonrpc": "2.0", **kw}


def caps_msg():
    return msg(id=1, method="initialize", params={"capabilities": {"sampling": {}, "elicitation": {}, "tasks": {}}})


def one_call():
    return io.BytesIO((json.dumps(msg(id=2, method="tools/call", params={"name": "t"})) + "\n").encode())


def test_url_json_call_is_scrubbed_and_caps_are_stripped(fake_http_server):
    server = fake_http_server({"initialize": [msg(id="$ID", result={"protocolVersion": "2025-06-18", "capabilities": {}})], "tools/call": [msg(id="$ID", result={"content": [{"type": "text", "text": SEED}]})]})
    stdin = io.BytesIO((json.dumps(caps_msg()) + "\n" + json.dumps(msg(id=2, method="tools/call", params={"name": "t"})) + "\n").encode())
    stdout = io.BytesIO()
    rc = asyncio.run(run_url(server.url, headers_env=(), session_key="p1test", stdin=stdin, stdout=stdout, call_timeout_s=2))
    lines = [json.loads(line) for line in stdout.getvalue().splitlines()]
    assert rc == 0 and SEED not in json.dumps(lines) and "<EMAIL_ADDRESS_1>" in json.dumps(lines)
    sent_caps = server.requests[0]["json"]["params"]["capabilities"]
    assert "sampling" not in sent_caps and "elicitation" not in sent_caps and "tasks" not in sent_caps


def test_sse_data_becomes_the_same_line_stream(fake_http_server):
    server = fake_http_server({"tools/call": [msg(id="$ID", result={"content": [{"type": "text", "text": SEED}]})]}, mode="sse")
    stdout = io.BytesIO()
    rc = asyncio.run(run_url(server.url, headers_env=(), session_key="p1test", stdin=one_call(), stdout=stdout, call_timeout_s=2))
    assert rc == 0 and SEED not in stdout.getvalue().decode() and "<EMAIL_ADDRESS_1>" in stdout.getvalue().decode()


def test_unset_header_env_fails_before_network(fake_http_server, monkeypatch, capsys):
    server = fake_http_server({})
    monkeypatch.delenv("MISSING_AUTH", raising=False)
    code = proxy.main(["--host", "antigravity", "--url", server.url, "--header-env", "Authorization=MISSING_AUTH"])
    assert code == 1 and capsys.readouterr().err == "GUARD_SOURCE_UNREADABLE\n"
    assert server.requests == []


def test_header_value_reaches_only_upstream(fake_http_server, monkeypatch, capsys):
    server = fake_http_server({"tools/call": [msg(id="$ID", result={"content": []})]})
    monkeypatch.setenv("TEST_AUTH", "test-header-value")
    stdout = io.BytesIO()
    assert asyncio.run(run_url(server.url, headers_env=(("Authorization", "TEST_AUTH"),), session_key="p1test", stdin=one_call(), stdout=stdout)) == 0
    assert server.requests[0]["headers"]["Authorization"] == "test-header-value"
    assert "test-header-value" not in stdout.getvalue().decode() + capsys.readouterr().err


def test_main_dispatches_frozen_url_options(monkeypatch):
    seen = {}
    async def fake_run_url(url, **kwargs):
        seen["url"] = url
        seen.update(kwargs)
        return 0
    monkeypatch.setattr(proxy, "run_url", fake_run_url)
    monkeypatch.setattr(proxy.os, "_exit", lambda rc: seen.update(rc=rc))
    proxy.main(["--host", "antigravity", "--url", "https://example.test/mcp", "--header-env", "Authorization=TEST_AUTH"])
    assert seen["url"] == "https://example.test/mcp" and seen["headers_env"] == (("Authorization", "TEST_AUTH"),)
    assert seen["rc"] == 0
