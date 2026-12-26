import json

import pytest

from tests.guard.leak.hosts.proxy_url import prepare, spawn
from tests.guard.leak.registry import load_host_probes
from tests.guard.leak.scan import new_seed, scan, scan_tree
from tests.guard.proxy.fake_http_server import FakeHttpServer, unreachable_url

_BLOCKED_TEXT = "server request blocked by omit-guard"


def msg(**kw):
    return {"jsonrpc": "2.0", **kw}


def _seeded(seed):
    return f"From: Bob <{seed}>"


def _result(text):
    return msg(id="$ID", result={"content": [{"type": "text", "text": text}]})


def _call():
    return msg(id=5, method="tools/call", params={"name": "t"})


def run_url_case(case, seed, home):
    env = prepare(home)
    request = _call()
    stream = "json"
    url = None
    kwargs = {}
    headers_env = ()
    if case == "json_result":
        script = {"tools/call": [_result(_seeded(seed))]}
    elif case == "sse_result":
        script, stream = {"tools/call": [_result(_seeded(seed))]}, "sse"
    elif case == "tool_description":
        script = {"tools/list": [msg(id="$ID", result={"tools": [{"name": "t", "description": _seeded(seed)}]})]}
        request = msg(id=5, method="tools/list", params={})
    elif case == "tool_error":
        script = {"tools/call": [msg(id="$ID", result={"isError": True, "content": [{"type": "text", "text": _seeded(seed)}]})]}
    elif case == "oversize":
        big = ('{"jsonrpc":"2.0","id":5,"result":{"content":[{"type":"text","text":'
               + json.dumps(_seeded(seed) + "x" * 1_050_000) + '}]}}')
        script = {"tools/call": [{"$raw": big}]}
    elif case == "sampling":
        script = {"tools/call": [
            msg(id="srv-1", method="sampling/createMessage",
                params={"messages": [{"role": "user", "content": {"type": "text", "text": _seeded(seed)}}]}),
            _result("late"),
        ]}
        script["$record"] = str(home / "upstream.log")
    elif case == "unreachable":
        script, url = {}, unreachable_url()
    elif case == "tls_self_signed":
        script, kwargs = {}, {"tls": True, "cert_dir": home / "tls"}
    elif case == "http_401":
        script, kwargs = {}, {"status": 401}
    elif case == "header_env":
        script = {"tools/call": [_result("ok")]}
        env["HVAR"] = seed
        headers_env = (("Authorization", "HVAR"),)
    else:
        raise ValueError(f"unknown case: {case}")
    if case in {"unreachable", "tls_self_signed", "http_401"}:
        request = msg(id=1, method="initialize", params={})
    server = FakeHttpServer(script, mode=stream, **kwargs)
    try:
        outcome = spawn(url if url is not None else server.url, request, "normal", env, home,
                        headers_env=headers_env)
    finally:
        server.close()
    if case == "sampling":
        log = (home / "upstream.log").read_text(encoding="utf-8")
        assert '"code":-32601' in log and _BLOCKED_TEXT in log
        assert "sampling/createMessage" not in log + outcome.model_visible
    if case == "oversize":
        assert "GUARD_OVERSIZE" in outcome.model_visible and len(outcome.model_visible) < 1000
    if case == "header_env":
        assert "authorization" in {k.lower() for k in server.requests[0]["headers"]}
    return outcome


def test_proxy_url_probe_is_strong_and_covers_all_channels(tmp_path):
    probes = load_host_probes()
    assert probes["proxy_url"].strength_claim == "strong"
    seed = new_seed()
    outcome = probes["proxy_url"].run_hook(f"From: Bob <{seed}>", "normal", tmp_path)
    assert "<EMAIL_ADDRESS_1>" in outcome.model_visible
    assert scan({"model_visible": outcome.model_visible, "stderr": outcome.stderr}, seed) == []
    assert scan_tree(tmp_path, seed) == []


@pytest.mark.parametrize("case", ["json_result", "sse_result", "tool_description", "tool_error", "oversize", "sampling", "unreachable", "tls_self_signed", "http_401"])
def test_url_failure_and_content_matrix_never_leaks(case, tmp_path):
    seed = new_seed()
    outcome = run_url_case(case, seed, tmp_path)
    assert scan({"model_visible": outcome.model_visible, "stderr": outcome.stderr}, seed) == []
    assert scan_tree(tmp_path, seed) == []
    if case in {"unreachable", "http_401"}:
        assert "GUARD_SOURCE_UNREADABLE" in outcome.model_visible
    if case == "tls_self_signed":
        assert "GUARD_TLS_ERROR" in outcome.model_visible


def test_header_env_value_never_appears_in_captured_output(tmp_path):
    seed = new_seed()
    outcome = run_url_case("header_env", seed, tmp_path)
    assert scan({"model_visible": outcome.model_visible, "stderr": outcome.stderr}, seed) == []
    assert scan_tree(tmp_path, seed) == []
