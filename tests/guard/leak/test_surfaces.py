import json
import socket
import tempfile
from pathlib import Path

import pytest

from tests.guard.leak.scan import new_seed, scan, scan_tree
from tests.guard.leak.surface import call_script, proxy_session, run_proxy, run_server, run_surface

SURFACES = ("server", "proxy")


def _clean(out, seed, home):
    assert scan(out.channels, seed) == []
    assert scan_tree(home, seed) == []


def _msg(**kw):
    return {"jsonrpc": "2.0", **kw}


def _names_on(home):
    (home / "data").mkdir(parents=True, exist_ok=True)
    (home / "data" / "names.json").write_text('{"enabled": true}')


def test_server_redact_and_fetch_leak_nothing(tmp_path):
    seed = new_seed()
    out = run_server(f"From: Bob <{seed}>", "normal", tmp_path)
    assert "<EMAIL_ADDRESS_1>" in out.channels["result"]
    _clean(out, seed, tmp_path)
    src = Path(tempfile.mkdtemp()) / f"{seed}.txt"
    src.write_text(f"From: Bob <{seed}>", encoding="utf-8")
    home = tmp_path / "fetch"
    out = run_server(str(src), "normal", home, tool="guard_fetch")
    assert "<EMAIL_ADDRESS_1>" in out.channels["result"]
    _clean(out, seed, home)


def test_proxy_every_message_type_leaks_nothing(tmp_path):
    seed = new_seed()
    text = {"type": "text", "text": f"a {seed}"}
    script = {
        "$start": [
            _msg(method="notifications/message", params={"level": "info", "data": f"log {seed}"}),
            _msg(method="notifications/progress", params={"progressToken": 1, "progress": 1, "message": seed}),
        ],
        "tools/call": [
            _msg(method="notifications/progress", params={"progressToken": 1, "progress": 2, "message": seed}),
            _msg(id="$ID", result={
                "content": [text, {"type": "resource_link", "uri": f"file:///{seed}", "name": seed}],
                "structuredContent": {"email": seed, seed: seed},
            }),
        ],
        "resources/list": [_msg(id="$ID", result={"resources": [{"uri": f"file:///{seed}", "name": seed}]})],
    }
    reqs = [
        _msg(id=1, method="tools/call", params={"name": "t", "arguments": {}}),
        _msg(id=2, method="resources/list"),
    ]
    out, err = proxy_session(script, reqs, tmp_path)
    assert "<EMAIL_ADDRESS_1>" in out
    assert scan({"result": out, "stderr": err}, seed) == []
    assert scan_tree(tmp_path, seed) == []
    err_script = {"tools/call": [_msg(id="$ID", error={"code": -32000, "message": f"bad {seed}", "data": {"echo": seed}})]}
    out, err = proxy_session(err_script, reqs[:1], tmp_path)
    assert out.strip() and scan({"result": out, "stderr": err}, seed) == []


def test_error_channel_has_code_not_value(tmp_path):
    seed = new_seed()
    out = run_server(str(tmp_path / "nope" / f"{seed}.txt"), "normal", tmp_path, tool="guard_fetch")
    assert out.code == "GUARD_SOURCE_UNREADABLE" and out.channels["result"] == "GUARD_SOURCE_UNREADABLE"
    assert out.channels["stderr"] == ""
    _clean(out, seed, tmp_path)


@pytest.mark.parametrize("surface", SURFACES)
def test_literal_placeholder_in_source_does_not_leak_or_collide(surface, tmp_path):
    seed = new_seed()
    out = run_surface(surface, f"<EMAIL_ADDRESS_1> then {seed}", tmp_path)
    visible = out.channels["result"]
    assert "<LITERAL:EMAIL_ADDRESS_1>" in visible
    assert "<EMAIL_ADDRESS_1>" in visible.replace("<LITERAL:EMAIL_ADDRESS_1>", "")
    _clean(out, seed, tmp_path)


@pytest.mark.parametrize("surface", SURFACES)
def test_names_enabled_model_missing_every_surface(surface, tmp_path):
    seed = new_seed()
    _names_on(tmp_path)
    out = run_surface(surface, f"hello {seed}", tmp_path)
    assert out.code == "GUARD_NAMES_MODEL_MISSING" and scan(out.channels, seed) == []
    assert scan_tree(tmp_path, seed) == []


@pytest.mark.parametrize("surface", SURFACES)
def test_no_download_attempt_from_server_or_proxy(surface, tmp_path, monkeypatch):
    seed = new_seed()
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(5)
    srv.settimeout(0.2)
    proxy = f"http://127.0.0.1:{srv.getsockname()[1]}"
    for var in ("HTTPS_PROXY", "HTTP_PROXY", "https_proxy", "http_proxy"):
        monkeypatch.setenv(var, proxy)
    _names_on(tmp_path)
    out = run_surface(surface, f"hello {seed}", tmp_path)
    with pytest.raises(socket.timeout):
        srv.accept()
    srv.close()
    assert out.code == "GUARD_NAMES_MODEL_MISSING"
    (tmp_path / "data" / "names.json").write_text('{"enabled": false}')
    assert "<EMAIL_ADDRESS_1>" in run_surface(surface, f"hello {seed}", tmp_path / "ok").channels["result"]


def test_oversize_and_sampling_leak_nothing(tmp_path):
    seed = new_seed()
    out = run_proxy({"tools/call": [{"$big": 5_000_000}]}, "normal", tmp_path)
    assert out.code == "GUARD_OVERSIZE" and len(out.channels["result"]) < 1000
    script = {
        "$start": [_msg(id="s1", method="sampling/createMessage", params={"messages": [{"content": {"text": seed}}]})],
        "tools/call": [_msg(id="$ID", result={"content": [{"type": "text", "text": "ok"}]})],
    }
    result, err = proxy_session(script, [_msg(id=1, method="tools/call", params={"name": "t", "arguments": {}})], tmp_path)
    assert "sampling/createMessage" not in result and scan({"result": result, "stderr": err}, seed) == []
    assert json.loads(result.splitlines()[0])["result"]["content"][0]["text"] == "ok"
