import importlib.util
import io
import json
import pathlib
import sys

import pytest

sys.dont_write_bytecode = True

ROOT = pathlib.Path(__file__).resolve().parents[3] / "packages" / "omit-guard" / "adapters"
SEED = "jane.roe@example.com"
FAILED = "[omit-guard: redaction failed, content withheld]"


def _note():
    from omit_guard.placeholders import NOTE
    return NOTE


def _load(host, rel):
    spec = importlib.util.spec_from_file_location(f"{host}_{pathlib.Path(rel).stem}", ROOT / host / rel)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_core_annotate_once_json_and_plain():
    from omit_guard.placeholders import NOTE, annotate_result
    assert annotate_result("hi <PERSON_1>", "k") == "hi <PERSON_1>" + NOTE
    assert annotate_result("hi <PERSON_1>", "k") == "hi <PERSON_1>"
    assert annotate_result("hi <PERSON_1>", "k2").endswith(NOTE)
    assert annotate_result('{"a": "<PERSON_1>"}', "k3") == '{"a": "<PERSON_1>"}'
    assert annotate_result("no tokens", "k3") == "no tokens"
    assert annotate_result("hi <PERSON_1>", "k3").endswith(NOTE)


def test_core_flag_persists_across_store_connections():
    from omit_guard.store import Store
    for expected in (True, False):
        st = Store.open()
        try:
            assert st.note_claim("sess") is expected
        finally:
            st.close()


def test_purge_session_clears_flag():
    from omit_guard.store import Store
    st = Store.open()
    try:
        assert st.note_claim("sess") and not st.note_claim("sess")
        st.purge_session("sess")
        assert st.note_claim("sess")
    finally:
        st.close()


def test_core_store_failure_appends_every_time(monkeypatch):
    from omit_guard import placeholders
    monkeypatch.setattr(placeholders, "_claim", lambda k: (_ for _ in ()).throw(RuntimeError()))
    assert placeholders.annotate_result("<PERSON_1>", "k").endswith(placeholders.NOTE)
    assert placeholders.annotate_result("<PERSON_1>", "k").endswith(placeholders.NOTE)


def test_mcp_guard_redact_note_once_not_json():
    from omit_guard.mcp_server import handle_call
    err, out = handle_call("guard_redact", {"text": f"mail {SEED}"}, session_key="m1")
    assert not err and out["text"].endswith(_note())
    err, out = handle_call("guard_redact", {"text": f"mail {SEED}"}, session_key="m1")
    assert _note() not in out["text"]
    err, out = handle_call("guard_redact", {"text": json.dumps({"e": SEED})}, session_key="m2")
    assert _note() not in out["text"]


def test_mcp_guard_fetch_note(monkeypatch):
    from omit_guard import api
    from omit_guard.mcp_server import handle_call
    from omit_guard.types import FetchResult
    monkeypatch.setattr(api, "fetch", lambda s, *, session_key, types=None: FetchResult(
        "to <EMAIL_ADDRESS_1>", {"EMAIL_ADDRESS": 1}, "a.txt", "text"))
    err, out = handle_call("guard_fetch", {"source": "x"}, session_key="m3")
    assert not err and out["text"].endswith(_note())
    err, out = handle_call("guard_fetch", {"source": "x"}, session_key="m3")
    assert _note() not in out["text"]


def test_mcp_store_failure_falls_back(monkeypatch):
    from omit_guard import placeholders
    from omit_guard.mcp_server import handle_call
    monkeypatch.setattr(placeholders, "_claim", lambda k: (_ for _ in ()).throw(RuntimeError()))
    err, out = handle_call("guard_redact", {"text": f"mail {SEED}"}, session_key="m4")
    assert not err and out["text"].endswith(_note())


def _claude(text):
    post = _load("claude", "hooks/post_tool_use.py")
    raw = json.dumps({"tool_name": "Read", "tool_response": {"file": {"content": text}}})
    return json.loads(post.run(raw))["hookSpecificOutput"]["updatedToolOutput"]["file"]["content"]


def test_claude_hook_note_once_not_json_not_withheld():
    assert _claude(f"mail {SEED}").endswith(_note())
    assert _note() not in _claude(f"mail {SEED}")


def test_claude_hook_json_never_noted():
    assert _note() not in _claude(json.dumps({"e": SEED}))


def test_claude_hook_withheld_never_noted(names_missing):
    out = _claude(f"mail {SEED}")
    assert "content withheld]" in out and _note() not in out


def test_claude_hook_store_failure_falls_back(monkeypatch):
    from omit_guard import placeholders
    monkeypatch.setattr(placeholders, "_claim", lambda k: (_ for _ in ()).throw(RuntimeError()))
    assert _claude(f"mail {SEED}").endswith(_note())
    assert _claude(f"mail {SEED}").endswith(_note())


def _copilot(monkeypatch, capsys, text):
    hook = _load("copilot", "hooks/post_tool_use.py")
    payload = {"cwd": ".", "toolName": "view", "toolResult": {"resultType": "success", "textResultForLlm": text}}
    monkeypatch.setattr(sys, "stdin", type("S", (), {"buffer": io.BytesIO(json.dumps(payload).encode())})())
    hook.main()
    return json.loads(capsys.readouterr().out)["modifiedResult"]["textResultForLlm"]


def test_copilot_hook_note_once_json_withheld(monkeypatch, capsys):
    assert _copilot(monkeypatch, capsys, f"mail {SEED}").endswith(_note())
    assert _note() not in _copilot(monkeypatch, capsys, f"mail {SEED}")
    assert _note() not in _copilot(monkeypatch, capsys, json.dumps({"e": SEED}))


def test_copilot_hook_withheld_and_store_failure(monkeypatch, capsys, names_missing):
    out = _copilot(monkeypatch, capsys, f"mail {SEED}")
    assert "content withheld]" in out and _note() not in out


def test_copilot_hook_store_failure_falls_back(monkeypatch, capsys):
    from omit_guard import placeholders
    monkeypatch.setattr(placeholders, "_claim", lambda k: (_ for _ in ()).throw(RuntimeError()))
    assert _copilot(monkeypatch, capsys, f"mail {SEED}").endswith(_note())
    assert _copilot(monkeypatch, capsys, f"mail {SEED}").endswith(_note())


def _anti(result):
    mod = _load("antigravity", "hooks/after_tool.py")
    raw = json.dumps({"cwd": ".", "toolCall": {"name": "read_file", "args": {}}, "result": result}).encode()
    return mod._decide(raw)


def test_antigravity_note_once_json_store_failure(monkeypatch):
    assert _anti(f"mail {SEED}").endswith(_note())
    assert _note() not in _anti(f"mail {SEED}")
    assert _note() not in _anti(json.dumps({"e": SEED}))
    from omit_guard import placeholders
    monkeypatch.setattr(placeholders, "_claim", lambda k: (_ for _ in ()).throw(RuntimeError()))
    assert _anti(f"mail {SEED} again").endswith(_note())


def test_antigravity_withheld_never_noted(names_missing):
    with pytest.raises(Exception) as e:
        _anti(f"mail {SEED}")
    assert getattr(e.value, "code", None) == "GUARD_NAMES_MODEL_MISSING"


def _result(text):
    return {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": text}]}}


def test_proxy_annotate_call_once_json_and_first_item_only():
    from omit_guard.proxy import annotate_call
    out = annotate_call(_result("a <PERSON_1>"), "pk")
    assert out["result"]["content"][0]["text"].endswith(_note())
    assert _note() not in annotate_call(_result("a <PERSON_1>"), "pk")["result"]["content"][0]["text"]
    assert _note() not in annotate_call(_result('{"a": "<PERSON_1>"}'), "pk2")["result"]["content"][0]["text"]
    two = {"result": {"content": [{"type": "text", "text": "x"}, {"type": "text", "text": "b <PERSON_2>"},
                                  {"type": "text", "text": "c <PERSON_3>"}]}}
    texts = [c["text"] for c in annotate_call(two, "pk3")["result"]["content"]]
    assert texts[0] == "x" and texts[1].endswith(_note()) and texts[2] == "c <PERSON_3>"
    assert annotate_call({"result": {"isError": True}}, "pk") == {"result": {"isError": True}}
    assert annotate_call({"error": {}}, "pk") == {"error": {}}


def test_proxy_annotate_call_store_failure(monkeypatch):
    from omit_guard import placeholders
    from omit_guard.proxy import annotate_call
    monkeypatch.setattr(placeholders, "_claim", lambda k: (_ for _ in ()).throw(RuntimeError()))
    assert annotate_call(_result("a <PERSON_1>"), "pk")["result"]["content"][0]["text"].endswith(_note())
