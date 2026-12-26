import json

import pytest

from .conftest import SEED, msg


def caps_msg():
    return msg(id=1, method="initialize", params={
        "protocolVersion": "2025-06-18",
        "capabilities": {"sampling": {}, "elicitation": {}, "roots": {"listChanged": True}}})


def test_client_caps_stripped_before_forward():
    from omit_guard.proxy import strip_client_caps
    m = caps_msg()
    m["params"]["capabilities"]["tasks"] = {}
    caps = strip_client_caps(m)["params"]["capabilities"]
    assert "tasks" not in caps and "sampling" not in caps and "elicitation" not in caps and caps["roots"] == {"listChanged": True}


@pytest.mark.parametrize("m", [msg(id=1, method="initialize"), msg(id=1, method="initialize", params=[]),
                               msg(id=1, method="initialize", params={"capabilities": 5})])
def test_strip_client_caps_tolerates_odd_shapes(m):
    from omit_guard.proxy import strip_client_caps
    assert strip_client_caps(m) == m


@pytest.mark.parametrize("transport", ["stdio", "http"], indirect=True)
def test_child_never_sees_sampling_cap(proxy_proc, transport):
    p = proxy_proc({"initialize": [msg(id="$ID", result={"protocolVersion": "2025-06-18", "capabilities": {}})]},
                   record=True, transport=transport)
    p.send(caps_msg())
    assert p.recv()["id"] == 1
    caps = p.wait_child(1)[0]["params"]["capabilities"]
    assert "sampling" not in caps and "elicitation" not in caps and "roots" in caps


@pytest.mark.parametrize("method", ["sampling/createMessage", "elicitation/create"])
@pytest.mark.parametrize("transport", ["stdio", "http"], indirect=True)
def test_server_sampling_and_elicitation_answered_with_error(proxy_proc, transport, method):
    p = proxy_proc({"tools/call": [msg(id=900, method=method, params={"messages": [{"content": {"text": SEED}}]}),
                                   msg(id="$ID", result={"content": []})]}, record=True, transport=transport)
    p.send(msg(id=2, method="tools/call", params={"name": "t"}))
    seen = p.recv_all(timeout=2.0)
    assert [m["id"] for m in seen] == [2] and SEED not in json.dumps(seen)
    reply = p.wait_child(2)[1]
    assert reply["id"] == 900 and reply["error"]["code"] == -32601
    assert reply["error"]["message"] == "server request blocked by omit-guard"


# roots is deliberately not stripped: roots/list is an allowed method and carries no model-bound text.
def test_roots_list_still_relayed(proxy_proc):
    p = proxy_proc({"$start": [msg(id="srv-1", method="roots/list")]})
    assert p.recv() == msg(id="srv-1", method="roots/list")


def test_listed_tools_keeps_only_names_the_redactor_leaves_alone():
    from omit_guard.proxy import listed_from
    listed = {"old"}
    src = {"tools": [{"name": "t"}, {"name": "123456789012"}, {"name": SEED}, {"name": "ok.name-2"}, {"x": 1}, 7]}
    out = {"tools": [{"name": "t"}, {"name": "<PHONE_NUMBER_0>"}, {"name": "<EMAIL_ADDRESS_1>"},
                     {"name": "ok.name-2"}, {"x": 1}, 7]}
    listed_from(src, out, listed)
    assert listed == {"t", "ok.name-2"}


def test_listed_tools_regex_alone_is_not_a_whitelist():
    from omit_guard.proxy import listed_from
    listed = set()
    listed_from({"tools": [{"name": "alice"}]}, {"tools": [{"name": "<PERSON_1>"}]}, listed)
    assert listed == set()


def test_listed_tools_tolerates_malformed():
    from omit_guard.proxy import listed_from
    listed = {"a"}
    listed_from({"tools": "x"}, {"tools": "x"}, listed)
    assert listed == set()


def schema(depth):
    node = {"type": "string", "default": SEED}
    for _ in range(depth):
        node = {"type": "object", "properties": {"a": node}}
    return node


def depth_of(node):
    n = 0
    while "properties" in node:
        node = node["properties"]["a"]
        n += 1
    return n


@pytest.mark.parametrize("depth", [30, 150])
def test_deep_input_schema_relayed(proxy_proc, depth):
    res = msg(id="$ID", result={"tools": [{"name": "t", "inputSchema": schema(depth)}]})
    p = proxy_proc({"tools/list": [res]})
    p.send(msg(id=3, method="tools/list"))
    r = p.recv()
    assert SEED not in json.dumps(r)
    assert depth_of(r["result"]["tools"][0]["inputSchema"]) == depth


def test_5000_deep_input_schema_withheld(proxy_proc):
    raw = ('{"jsonrpc":"2.0","id":3,"result":{"tools":[{"name":"t","inputSchema":'
           + '{"properties":{"a":' * 2500 + "1" + "}}" * 2500 + "}]}}")
    p = proxy_proc({"tools/list": [{"$raw": raw}]})
    p.send(msg(id=3, method="tools/list"))
    r = p.recv()
    assert r["id"] == 3 and r["error"]["message"] == "GUARD_OVERSIZE"


@pytest.mark.parametrize("transport", ["stdio", "http"], indirect=True)
def test_tools_list_end_to_end_strips_output_schema_and_redacts(proxy_proc, transport):
    tool = {"name": "t", "description": SEED, "inputSchema": {"type": "object", "properties": {"a": {"default": SEED}}},
            "outputSchema": {"type": "object"}}
    p = proxy_proc({"tools/list": [msg(id="$ID", result={"tools": [tool]})]}, transport=transport)
    p.send(msg(id=3, method="tools/list"))
    r = p.recv()
    t = r["result"]["tools"][0]
    assert SEED not in json.dumps(r) and "outputSchema" not in t and t["name"] == "t"


def test_list_changed_restrips_new_list(proxy_proc):
    tool = {"name": "u", "description": SEED, "outputSchema": {"type": "object"}}
    p = proxy_proc({"tools/list": [msg(method="notifications/tools/list_changed"),
                                   msg(id="$ID", result={"tools": [tool]})]})
    p.send(msg(id=3, method="tools/list"))
    assert p.recv()["method"] == "notifications/tools/list_changed"
    r = p.recv()
    assert "outputSchema" not in r["result"]["tools"][0] and SEED not in json.dumps(r)
