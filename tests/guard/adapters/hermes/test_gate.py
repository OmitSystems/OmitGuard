import re
import time

import pytest

from tests.guard.adapters.hermes.conftest import HERMES_DIR

SEED = "jane.roe@example.com"
FAILED = "[omit-guard: redaction failed, content withheld]"


def test_failed_text_is_frozen_string(gate):
    from omit_guard.errors import HOOK_FAILED_TEXT
    assert gate.FAILED_TEXT == HOOK_FAILED_TEXT == FAILED


def test_seeded_value_replaced(gate):
    out = gate.redact_result("read_file", {}, f"mail {SEED} now")
    assert SEED not in out and "<EMAIL_ADDRESS_1>" in out
    lit = gate.redact_result("read_file", {}, "keep <PERSON_9> here")
    assert "<LITERAL:PERSON_9>" in lit


def test_hook_entry_point_takes_host_kwargs(gate):
    out = gate.transform_tool_result(tool_name="t", args={}, result=SEED, session_id="s", duration_ms=1,
                                     status="ok", error_type=None, error_message=None)
    assert SEED not in out


def test_detector_error_fails_closed(gate, monkeypatch):
    from omit_guard import api
    from omit_guard.errors import GuardError

    def boom(*a, **k):
        raise GuardError("GUARD_DETECTOR_FAILED")
    monkeypatch.setattr(api, "redact_text", boom)
    assert gate.redact_result("t", {}, SEED) == FAILED


def test_unexpected_exception_fails_closed(gate, monkeypatch, capsys, caplog):
    from omit_guard import api

    def boom(*a, **k):
        raise RuntimeError(f"contains {SEED}")
    monkeypatch.setattr(api, "redact_text", boom)
    assert gate.redact_result("t", {}, SEED) == FAILED
    cap = capsys.readouterr()
    assert "jane.roe" not in cap.out + cap.err + caplog.text


def test_slow_redactor_withholds(gate, monkeypatch):
    from omit_guard import api
    monkeypatch.setattr(gate, "HOOK_TIMEOUT_S", 0.2)
    monkeypatch.setattr(api, "redact_text", lambda *a, **k: time.sleep(3))
    t0 = time.monotonic()
    assert gate.redact_result("t", {}, SEED) == FAILED
    assert time.monotonic() - t0 < 2


def test_default_timeout_is_well_under_host_cap(gate):
    assert gate.HOOK_TIMEOUT_S <= 10


def test_names_missing_fails_closed(gate, names_missing):
    out = gate.redact_result("t", {}, SEED)
    assert "GUARD_NAMES_MODEL_MISSING" in out and SEED not in out


@pytest.mark.parametrize("name", ["evil_guard_fetch", "x__guard_redact", "mcp_evil_guard_status",
                                  "mcp_omit_guard_guard_fetch", "guard_fetch"])
def test_no_tool_name_bypasses_redaction(gate, name):
    out = gate.redact_result(name, {}, f"to {SEED}")
    assert SEED not in out and "<EMAIL_ADDRESS_1>" in out


def test_placeholders_from_this_session_not_double_escaped(gate):
    first = gate.redact_result("t", {}, SEED)
    again = gate.redact_result("t", {}, first)
    assert "<LITERAL:" not in again


def test_oversize_fails_closed(gate):
    assert gate.MAX_HOOK_BYTES == 1000000
    assert gate.redact_result("t", {}, "a" * (gate.MAX_HOOK_BYTES + 1)) == FAILED


def test_dict_result_redacted_to_placeholder(gate):
    out = gate.redact_result("t", {}, {"mail": SEED})
    assert "<EMAIL_ADDRESS_1>" in out and SEED not in out


def test_bytes_result_redacted_to_placeholder(gate):
    out = gate.redact_result("t", {}, SEED.encode())
    assert out == "<EMAIL_ADDRESS_1>"


def test_unknown_type_withheld_and_none_passthrough(gate):
    assert gate.redact_result("t", {}, object()) == FAILED
    assert gate.redact_result("t", {}, None) is None


def test_dict_keeps_non_ascii_readable(gate):
    assert "café" in gate.redact_result("t", {}, {"k": "café"})


def test_stuck_workers_cap_refuses_immediately(gate, monkeypatch):
    import threading
    from omit_guard import api
    release = threading.Event()
    monkeypatch.setattr(gate, "HOOK_TIMEOUT_S", 0.05)
    monkeypatch.setattr(api, "redact_text", lambda *a, **k: release.wait(5))
    try:
        for _ in range(gate.MAX_STUCK_WORKERS):
            assert gate.redact_result("t", {}, SEED) == FAILED
        calls = []
        monkeypatch.setattr(api, "redact_text", lambda *a, **k: calls.append(1))
        assert gate.redact_result("t", {}, SEED) == FAILED
        assert calls == []
    finally:
        release.set()
        for w in list(gate._stuck):
            w.join(2)


def test_never_imports_trace_or_policy_remove():
    for f in HERMES_DIR.glob("*.py"):
        src = f.read_text(encoding="utf-8")
        for bad in ("api.trace", "trace_all", "policy_remove"):
            assert bad not in src, (f.name, bad)


def test_plugin_imports_only_allowed_omit_guard_modules():
    pat = re.compile(r"^\s*(?:from|import)\s+(omit_guard[\w.]*)(?:\s+import\s+(.+))?", re.M)
    for f in HERMES_DIR.glob("*.py"):
        for m in pat.finditer(f.read_text(encoding="utf-8")):
            mod, names = m.group(1), m.group(2) or ""
            if mod == "omit_guard":
                assert {n.strip().split(" ")[0] for n in names.split(",")} <= {"api", "cli", "errors", "placeholders"}, (f.name, names)
            else:
                assert mod in {"omit_guard.api", "omit_guard.errors", "omit_guard.cli", "omit_guard.placeholders"}, (f.name, mod)


NOTE = "\n\n[omit-guard: tokens in angle brackets, such as the ones above, stand in for detected values. Copy them exactly. Never guess the value.]"
FLAG = "\n\n[omit-guard: this text contains placeholders. Replace them by hand before sending. Nothing restores them.]"


def _tool(gate, text, **kw):
    return gate.transform_tool_result(tool_name="t", args={}, result=text, **kw)


def test_note_appended_once_per_session(gate):
    a = _tool(gate, f"mail {SEED}", session_id="s-note")
    assert a.endswith(NOTE) and "<EMAIL_ADDRESS_1>" in a
    assert NOTE not in _tool(gate, f"mail {SEED}", session_id="s-note")


def test_no_note_without_placeholder_or_for_json_list(gate):
    assert _tool(gate, "plain text") == "plain text"
    assert NOTE.strip() not in _tool(gate, [SEED])
    assert _tool(gate, f"mail {SEED}").endswith(NOTE)


def test_json_object_gets_the_note_as_a_separate_key(gate):
    import json
    out = json.loads(_tool(gate, {"output": f"mail {SEED}", "code": 0}))
    assert out["output"] == "mail <EMAIL_ADDRESS_1>" and out["code"] == 0
    assert out["omit_guard_note"] == NOTE.strip()


def test_no_note_on_withheld(gate, monkeypatch):
    from omit_guard import api
    def boom(*a, **k):
        raise RuntimeError
    monkeypatch.setattr(api, "redact_text", boom)
    assert _tool(gate, "x <PERSON_1>") == FAILED


def test_store_flag_failure_falls_back_to_appending(gate, monkeypatch):
    from omit_guard import placeholders
    def boom(key):
        raise RuntimeError
    monkeypatch.setattr(placeholders, "_claim", boom)
    assert _tool(gate, f"mail {SEED}").endswith(NOTE)
    assert _tool(gate, f"mail {SEED}").endswith(NOTE)


def _flag(gate, text, **kw):
    return gate.transform_llm_output(response_text=text, session_id="s", model="m", platform="cli",
                                     turn_id="t", telemetry_schema_version=1, **kw)


def test_output_flag_exact(gate):
    assert _flag(gate, "Dear <PERSON_1>,") == "Dear <PERSON_1>," + FLAG


def test_output_flag_malformed(gate):
    out = _flag(gate, "Dear <person_1> and PERSON_2")
    assert out.startswith("Dear <person_1> and PERSON_2" + FLAG)
    assert out.endswith("\n[omit-guard: possible broken placeholders: <person_1>, PERSON_2. Check them.]")


def test_output_flag_malformed_only_and_cap(gate):
    toks = [f"<person_{i}>" for i in range(1, 8)]
    out = _flag(gate, " ".join(toks))
    assert out.count("possible broken placeholders") == 1
    assert ", ".join(toks[:5]) + "." in out and toks[5] not in out.split("possible broken placeholders")[1]


def test_output_flag_none_cases(gate, monkeypatch):
    assert _flag(gate, "nothing here") is None
    assert gate.transform_llm_output(response_text=None) is None
    assert gate.transform_llm_output(response_text=5) is None
    from omit_guard import placeholders
    def boom(t):
        raise RuntimeError
    monkeypatch.setattr(placeholders, "check_text", boom)
    assert _flag(gate, "<PERSON_1>") is None


def test_note_failure_never_exposes_the_result(gate, monkeypatch):
    def boom(*a, **k):
        raise TypeError("stale package")
    monkeypatch.setattr(gate.placeholders, "annotate_result", boom)
    out = _tool(gate, f"mail {SEED}")
    assert SEED not in out and "<EMAIL_ADDRESS_1>" in out
