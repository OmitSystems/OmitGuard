import json

import pytest

from omit_guard import api
from omit_guard.errors import NON_TEXT_NOTE, GuardError
from omit_guard.proxy import error_reply, scrub
from omit_guard.types import RedactResult

from .conftest import SEED, msg

CASES = {
    "tools_call_text": msg(id=1, result={"content": [{"type": "text", "text": SEED}]}),
    "structured_content": msg(id=1, result={"content": [], "structuredContent": {"email": SEED}}),
    "embedded_resource": msg(id=1, result={"content": [{"type": "resource", "resource": {"uri": "file:///a", "text": SEED, "mimeType": "text/plain"}}]}),
    "resource_link_name": msg(id=1, result={"content": [{"type": "resource_link", "name": SEED, "uri": "file:///x"}]}),
    "resource_link_uri": msg(id=1, result={"content": [{"type": "resource_link", "name": "n", "uri": f"mailto:{SEED}"}]}),
    "error_message": msg(id=1, error={"code": -32000, "message": f"bad {SEED}"}),
    "error_data": msg(id=1, error={"code": -1, "message": "x", "data": {"detail": SEED}}),
    "log_notification": msg(method="notifications/message", params={"level": "info", "data": SEED}),
    "progress_message": msg(method="notifications/progress", params={"progressToken": 1, "progress": 1, "message": SEED}),
    "resources_list": msg(id=1, result={"resources": [{"uri": f"file:///{SEED}", "name": SEED, "description": SEED}]}),
    "prompts_list": msg(id=1, result={"prompts": [{"name": SEED, "description": SEED, "arguments": [{"name": "a", "description": SEED}]}]}),
    "prompts_get": msg(id=1, result={"messages": [{"role": "user", "content": {"type": "text", "text": SEED}}]}),
    "resources_read": msg(id=1, result={"contents": [{"uri": "file:///a", "text": SEED}]}),
}


@pytest.mark.parametrize("case", CASES)
def test_seeded_value_never_survives(case):
    out = scrub(CASES[case], session_key="p1test", listed_tools={"t"})
    assert SEED not in json.dumps(out)


def test_placeholder_replaces_seed():
    out = scrub(CASES["tools_call_text"], session_key="p1test", listed_tools=set())
    assert "<EMAIL_ADDRESS_1>" in json.dumps(out)


def test_structured_content_dropped():
    out = scrub(CASES["structured_content"], session_key="p1test", listed_tools=set())
    assert "structuredContent" not in out["result"]


def test_output_schema_dropped_from_tools_list():
    m = msg(id=1, result={"tools": [{"name": "t", "outputSchema": {"type": "object"}}]})
    out = scrub(m, session_key="p1test", listed_tools={"t"})
    assert "outputSchema" not in out["result"]["tools"][0]


def test_non_text_parts_replaced():
    m = msg(id=1, result={"content": [
        {"type": "image", "data": "AAAA", "mimeType": "image/png"},
        {"type": "resource", "resource": {"uri": "file:///b", "blob": "AAAA"}},
    ]})
    out = scrub(m, session_key="p1test", listed_tools=set())
    assert out["result"]["content"] == [{"type": "text", "text": NON_TEXT_NOTE}] * 2


def test_blob_in_resources_read_withheld():
    m = msg(id=1, result={"contents": [{"uri": "file:///a", "blob": "AAAA"}]})
    out = json.dumps(scrub(m, session_key="p1test", listed_tools=set()))
    assert "blob" not in out and NON_TEXT_NOTE in out


def test_redaction_failure_is_fail_closed():
    def boom(text, **kw):
        raise RuntimeError(SEED)
    api.set_redactor(boom)
    with pytest.raises(GuardError) as e:
        scrub(CASES["tools_call_text"], session_key="p1test", listed_tools=set())
    assert e.value.code == "GUARD_DETECTOR_FAILED"
    assert SEED not in str(e.value) and e.value.__cause__ is None and e.value.__suppress_context__


def test_redactor_changing_segment_count_fails_closed():
    api.set_redactor(lambda text, **kw: RedactResult("one", {}))
    with pytest.raises(GuardError):
        scrub(msg(id=1, result={"content": [{"type": "text", "text": "a"}, {"type": "text", "text": SEED}]}),
              session_key="p1test", listed_tools=set())


def test_error_reply_shapes():
    r = error_reply(msg(id=3, method="tools/call"), "GUARD_TIMEOUT")
    assert r["result"] == {"isError": True, "content": [{"type": "text", "text": "GUARD_TIMEOUT"}]}
    r = error_reply(msg(id=3, method="resources/read"), "GUARD_OVERSIZE")
    assert r["error"] == {"code": -32603, "message": "GUARD_OVERSIZE"}
    assert error_reply(msg(method="notifications/message"), "GUARD_TIMEOUT") is None


def test_listed_tool_name_kept_unlisted_name_redacted():
    tl = msg(id=1, result={"tools": [{"name": "t"}, {"name": SEED}]})
    out = scrub(tl, session_key="p1test", listed_tools={"t"})
    assert out["result"]["tools"][0]["name"] == "t" and SEED not in json.dumps(out)
    rl = msg(id=1, result={"content": [{"type": "resource_link", "name": "t", "uri": "u"}]})
    assert SEED not in json.dumps(scrub(rl, session_key="p1test", listed_tools={SEED}))


def test_unlisted_tool_name_goes_through_redactor():
    api.set_redactor(lambda text, **kw: RedactResult(text.replace("t", "X"), {}))
    tl = msg(id=1, result={"tools": [{"name": "t"}]})
    out = scrub(tl, session_key="p1test", listed_tools=set())
    assert out["result"]["tools"][0]["name"] == "X"


def test_one_redactor_call_per_message():
    calls = []

    def counting(text, **kw):
        calls.append(text)
        return RedactResult(text, {})

    api.set_redactor(counting)
    m = msg(id=1, result={"content": [{"type": "text", "text": f"{SEED} {i}"} for i in range(20)]})
    scrub(m, session_key="p1test", listed_tools=set())
    assert len(calls) == 1


NUMBERS = {
    "card": msg(id=1, result={"card": 4111111111111111}),
    "phone": msg(id=1, result={"phone": 14155550132}),
    "nine_digit": msg(id=1, result={"ssn": 123456789}),
    "float": msg(id=1, result={"f": 4111111111111111.0}),
    "nested_list": msg(id=1, result={"rows": [[4111111111111111]]}),
}
RAW_NUMBERS = {"card": "4111111111111111", "phone": "4155550132", "nine_digit": "123456789"}


@pytest.mark.parametrize("case", NUMBERS)
def test_numbers_are_redacted_fake(case):
    out = json.dumps(scrub(NUMBERS[case], session_key="p1test", listed_tools=set()))
    assert "4111111111111111" not in out and "14155550132" not in out and "123456789" not in out


@pytest.mark.parametrize("case", ["card", "phone", "float", "nested_list"])
def test_numbers_are_redacted_real(case):
    api.set_redactor(None)
    out = json.dumps(scrub(NUMBERS[case], session_key="p1test", listed_tools=set()))
    assert "4111111111111111" not in out and "14155550132" not in out


def test_unchanged_numbers_stay_numbers():
    m = msg(id=1, result={"progress": 3, "ratio": 0.5, "ok": True})
    assert scrub(m, session_key="p1test", listed_tools=set()) == m


@pytest.mark.parametrize("raw", ['{"jsonrpc":"2.0","id":1,"result":{"x":NaN}}', '{"x":Infinity}', '[-Infinity]'])
def test_non_standard_constants_rejected(raw):
    from omit_guard.proxy import _loads
    with pytest.raises(ValueError):
        _loads(raw)


def test_deep_structure_fails_closed():
    node = "x"
    for _ in range(500):
        node = [node]
    with pytest.raises(GuardError) as e:
        scrub(msg(id=1, result={"deep": node}), session_key="p1test", listed_tools=set())
    assert e.value.code == "GUARD_OVERSIZE"


def test_server_request_id_is_redacted_or_refused():
    with pytest.raises(GuardError):
        scrub(msg(id=SEED, method="roots/list"), session_key="p1test", listed_tools=set())


def test_known_methods_include_tasks():
    for method in ("tasks/get", "tasks/result", "tasks/list", "tasks/cancel",
                   "notifications/tasks/status", "notifications/elicitation/complete"):
        m = msg(method=method, params={})
        assert scrub(m, session_key="p1test", listed_tools=set()) == m


def test_known_limits_base64_not_decoded():
    import base64
    b64 = base64.b64encode(SEED.encode()).decode()
    out = scrub(msg(id=1, result={"content": [{"type": "text", "text": b64}]}),
                session_key="p1test", listed_tools=set())
    assert out["result"]["content"][0]["text"] == b64


def test_known_limits_structured_only_tool_shows_nothing():
    out = scrub(msg(id=1, result={"content": [], "structuredContent": {"a": 1}}),
                session_key="p1test", listed_tools=set())
    assert out["result"] == {"content": []}
