import json

import pytest

from omit_guard.errors import GuardError
from omit_guard.proxy import scrub

from .conftest import SEED, msg

SLOTS = {
    "type": msg(id=1, result={"content": [{"type": SEED, "text": "x"}]}),
    "method": msg(method=SEED, params={}),
    "mimeType": msg(id=1, result={"content": [{"type": "text", "text": "x", "mimeType": SEED}]}),
    "protocolVersion": msg(id=1, result={"protocolVersion": SEED, "capabilities": {}}),
    "id": msg(id=SEED, result={"content": []}),
    "meta_key": msg(id=1, result={"content": [], "_meta": {SEED: "v"}}),
    "structured_key": msg(id=1, result={"content": [], "structuredContent": {SEED: "v"}}),
    "capability_key": msg(id=1, result={"capabilities": {SEED: {}}}),
    "nested_id": msg(id=1, result={"resources": [{"id": SEED}]}),
    "nested_method": msg(id=1, result={"data": {"method": SEED}}),
    "jsonrpc": {"jsonrpc": SEED, "id": 1, "result": {}},
    "is_error": msg(id=1, result={"isError": SEED, "content": []}),
    "params_type": msg(method="notifications/message", params={"type": SEED}),
}


@pytest.mark.parametrize("slot", SLOTS)
def test_seeded_allowlist_slot_leaks_nothing(slot):
    try:
        out = json.dumps(scrub(SLOTS[slot], session_key="p1test", listed_tools={"t"}))
    except GuardError:
        return
    assert SEED not in out


@pytest.mark.parametrize("slot", ["method", "id", "jsonrpc", "is_error"])
def test_refused_with_bad_argument(slot):
    with pytest.raises(GuardError) as e:
        scrub(SLOTS[slot], session_key="p1test", listed_tools=set())
    assert e.value.code == "GUARD_BAD_ARGUMENT"


def test_valid_allowlist_values_untouched():
    m = msg(id="req-7", result={"isError": False, "content": [{"type": "text", "text": "ok", "mimeType": "text/plain"}]})
    assert scrub(m, session_key="p1test", listed_tools=set()) == m


def test_bad_id_type_refused():
    with pytest.raises(GuardError):
        scrub(msg(id={"a": 1}, result={}), session_key="p1test", listed_tools=set())


def test_known_methods_pass():
    for method in ("roots/list", "notifications/tools/list_changed", "ping"):
        m = msg(id=1, method=method, params={})
        assert scrub(m, session_key="p1test", listed_tools=set()) == m


def test_valid_protocol_version_kept():
    m = msg(id=1, result={"protocolVersion": "2025-06-18", "capabilities": {}})
    assert scrub(m, session_key="p1test", listed_tools=set()) == m
